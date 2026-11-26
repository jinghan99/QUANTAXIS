"""Time-split XGBoost training for the five frozen funnel features.

The source trainer split by stock rows, which leaks future dates. This module
splits by trading date, purges label overlap at boundaries, and records exact
train/valid/test windows in the manifest.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, precision_score, recall_score, roc_auc_score
import xgboost as xgb

FEATURE_NAMES = ('ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx')


def _hash(payload: Any) -> str:
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


def _commit(root: Path) -> str:
    try:
        return subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return 'unknown'


def build_dataset(frame: pd.DataFrame, feature_builder: Any, *, horizon: int,
                  threshold: float, min_bars: int) -> tuple[pd.DataFrame, list[str]]:
    if frame.empty:
        raise ValueError('training frame is empty')
    dates = sorted({value for value in frame['date'].tolist()})
    date_pos = {value: index for index, value in enumerate(dates)}
    pieces = []
    for security_id, group in frame.groupby('security_id', sort=False):
        group = group.sort_values('date').reset_index(drop=True)
        if group['date'].duplicated().any() or len(group) < min_bars:
            continue
        featured = feature_builder(group)
        featured['forward_return'] = featured['close'].shift(-horizon) / featured['close'] - 1.0
        featured['label'] = (featured['forward_return'] > threshold).astype(float)
        featured.loc[featured['forward_return'].isna(), 'label'] = np.nan
        featured['date_pos'] = featured['date'].map(date_pos)
        featured['security_id'] = security_id
        pieces.append(featured[['security_id', 'date', 'date_pos', 'forward_return',
                                'label', *FEATURE_NAMES]])
    if not pieces:
        raise ValueError('no security passed the training quality gate')
    dataset = pd.concat(pieces, ignore_index=True)
    dataset = dataset.replace([np.inf, -np.inf], np.nan)
    dataset = dataset.dropna(subset=[*FEATURE_NAMES, 'label', 'forward_return', 'date_pos'])
    if dataset.empty:
        raise ValueError('no labelled feature rows')
    return dataset, dates


def split_dataset(dataset: pd.DataFrame, dates: list[str], *, train_days: int,
                  valid_days: int, test_days: int, horizon: int,
                  gap_days: int = 10) -> dict[str, Any]:
    n = len(dates)
    if n < train_days + valid_days + test_days + 2 * gap_days + horizon:
        raise ValueError(
            f'not enough dates: {n} < train={train_days}+valid={valid_days}+test={test_days}'
            f'+gaps={2 * gap_days}+horizon={horizon}')
    test_start = n - test_days
    valid_end = test_start - gap_days
    valid_start = valid_end - valid_days
    train_end = valid_start - gap_days
    train_start = train_end - train_days
    if train_start < 0:
        raise ValueError('training window starts before available data')
    pos = dataset['date_pos'].astype(int)
    train_mask = (pos >= train_start) & (pos < train_end) & ((pos + horizon) < valid_start)
    valid_mask = (pos >= valid_start) & (pos < valid_end) & ((pos + horizon) < test_start)
    test_mask = (pos >= test_start) & (pos + horizon < n)
    if not train_mask.any() or not valid_mask.any() or not test_mask.any():
        raise ValueError('one of train/valid/test split is empty')
    return {
        'train': dataset[train_mask].copy(),
        'valid': dataset[valid_mask].copy(),
        'test': dataset[test_mask].copy(),
        'window': {
            'train_start': str(dates[train_start]), 'train_end': str(dates[train_end - 1]),
            'valid_start': str(dates[valid_start]), 'valid_end': str(dates[valid_end - 1]),
            'test_start': str(dates[test_start]), 'test_end': str(dates[-1]),
            'gap_days': gap_days, 'horizon': horizon,
        },
    }


def _rank_ic(frame: pd.DataFrame, prediction: np.ndarray) -> float | None:
    values = []
    work = frame[['date', 'forward_return']].copy()
    work['prediction'] = prediction
    for _, group in work.groupby('date'):
        if len(group) < 20 or group['prediction'].nunique() < 2 or group['forward_return'].nunique() < 2:
            continue
        value = group['prediction'].corr(group['forward_return'], method='spearman')
        if np.isfinite(value):
            values.append(float(value))
    return round(float(np.mean(values)), 6) if values else None


def train_model(dataset: pd.DataFrame, dates: list[str], *, train_days: int,
                valid_days: int, test_days: int, horizon: int, threshold: float,
                n_estimators: int, max_depth: int, learning_rate: float,
                subsample: float, colsample_bytree: float, reg_alpha: float,
                reg_lambda: float, early_stopping_rounds: int, n_jobs: int,
                random_state: int, gap_days: int = 10) -> dict[str, Any]:
    split = split_dataset(dataset, dates, train_days=train_days, valid_days=valid_days,
                          test_days=test_days, horizon=horizon, gap_days=gap_days)
    train, valid, test = split['train'], split['valid'], split['test']
    X_train = train[list(FEATURE_NAMES)].to_numpy(dtype=np.float32)
    y_train = train['label'].to_numpy(dtype=np.int8)
    X_valid = valid[list(FEATURE_NAMES)].to_numpy(dtype=np.float32)
    y_valid = valid['label'].to_numpy(dtype=np.int8)
    X_test = test[list(FEATURE_NAMES)].to_numpy(dtype=np.float32)
    y_test = test['label'].to_numpy(dtype=np.int8)
    positives = int(y_train.sum())
    negatives = int(len(y_train) - positives)
    scale_pos_weight = negatives / positives if positives else 1.0
    model = xgb.XGBClassifier(
        n_estimators=int(n_estimators), max_depth=int(max_depth),
        learning_rate=float(learning_rate), subsample=float(subsample),
        colsample_bytree=float(colsample_bytree), reg_alpha=float(reg_alpha),
        reg_lambda=float(reg_lambda), objective='binary:logistic',
        eval_metric='auc', early_stopping_rounds=int(early_stopping_rounds),
        scale_pos_weight=scale_pos_weight, n_jobs=int(n_jobs),
        random_state=int(random_state), tree_method='hist')
    model.fit(X_train, y_train, eval_set=[(X_valid, y_valid)], verbose=False)
    valid_probability = model.predict_proba(X_valid)[:, 1]
    test_probability = model.predict_proba(X_test)[:, 1]
    test_prediction = (test_probability >= 0.5).astype(np.int8)
    top_cut = float(np.quantile(test_probability, 0.9)) if len(test_probability) >= 20 else None
    top_mask = test_probability >= top_cut if top_cut is not None else np.zeros(len(test), dtype=bool)
    metrics = {
        'train_n': int(len(train)), 'valid_n': int(len(valid)), 'test_n': int(len(test)),
        'train_pos_rate': round(float(y_train.mean()), 6),
        'valid_auc': round(float(roc_auc_score(y_valid, valid_probability)), 6),
        'test_auc': round(float(roc_auc_score(y_test, test_probability)), 6),
        'test_brier': round(float(brier_score_loss(y_test, test_probability)), 6),
        'test_precision': round(float(precision_score(y_test, test_prediction, zero_division=0)), 6),
        'test_recall': round(float(recall_score(y_test, test_prediction, zero_division=0)), 6),
        'test_rank_ic': _rank_ic(test, test_probability),
        'top_decile_positive_rate': round(float((test.loc[top_mask, 'forward_return'] > 0).mean()), 6)
        if top_mask.any() else None,
        'top_decile_mean_return': round(float(test.loc[top_mask, 'forward_return'].mean()), 6)
        if top_mask.any() else None,
        'best_iteration': int(getattr(model, 'best_iteration', 0) or 0),
        'importance': {name: round(float(value), 8) for name, value in
                       zip(FEATURE_NAMES, model.feature_importances_)},
        'window': split['window'],
    }
    return {'model': model, 'metrics': metrics, 'split': split}


def write_artifact(result: dict[str, Any], output_dir: Path, *, as_of_date: str,
                   config: dict[str, Any], source_commit: str,
                   parameter_version: str, activate: bool = False) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    config_hash = _hash(config)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    model_version = f'xgb_{stamp}_{config_hash[:8]}'
    artifact_path = output_dir / f'{model_version}.json'
    result['model'].save_model(artifact_path)
    artifact_sha = sha256(artifact_path.read_bytes()).hexdigest()
    feature_names = list(FEATURE_NAMES)
    feature_schema_hash = sha256(json.dumps(feature_names, ensure_ascii=False,
                                            sort_keys=True, separators=(',', ':')
                                            ).encode('utf-8')).hexdigest()
    window = result['metrics']['window']
    manifest = {
        'schema_version': 1, 'mode': 'research', 'model_version': model_version,
        'artifact_file': artifact_path.name, 'artifact_sha256': artifact_sha,
        'runtime_version': xgb.__version__, 'feature_names': feature_names,
        'feature_schema_hash': feature_schema_hash, 'feature_shift_bars': 1,
        'training_end_date_upper_bound': window['valid_end'],
        'availability_date': window['valid_end'],
        'training_end_semantics': 'last validation date used for early stopping; labels purged at split boundaries',
        'training_parameter_version_id': parameter_version,
        'training_parameter_config_hash': config_hash,
        'training_data_window': window,
        'label_policy': {'horizon': int(config['horizon']),
                         'threshold': float(config['threshold']),
                         'semantics': 'forward return over N trading bars; not next-day probability'},
        'calibration': {'version': 'source_default_platt_v1_unvalidated', 'method': 'platt',
                        'platt_a': 1.25, 'platt_b': -0.1, 'strategy_bias': {},
                        'regime_bias': {}, 'validation': 'unverified'},
        'source_commit': source_commit, 'source_as_of_date': as_of_date,
        'production_eligible': False,
        'admission': 'research_only; time-split OOS metrics recorded, no production admission',
        'metrics': result['metrics'],
    }
    manifest_path = output_dir / f'manifest_{model_version}.json'
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2,
                                       allow_nan=False), encoding='utf-8')
    return {'model_version': model_version, 'manifest': manifest,
            'manifest_path': manifest_path, 'artifact_path': artifact_path,
            'artifact_sha256': artifact_sha, 'metrics': result['metrics']}
