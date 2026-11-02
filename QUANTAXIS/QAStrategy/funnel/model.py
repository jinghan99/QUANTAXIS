"""Frozen source XGBoost inference with explicit features and no data-source fallback.

This is one research component. A probability is not a complete funnel decision,
next-day return forecast, trading signal admission, or proof of calendar coverage.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from hashlib import sha256
import importlib.metadata
import json
import math
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd
from .contracts import Evidence, InputUnavailable, ProbabilityInput, SHANGHAI, identity
FEATURE_NAMES = ('ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx')

def calibrate(raw_probability: float, policy: dict[str, Any]) -> float:
    """Frozen source default Platt transform; not an empirically admitted calibrator."""
    if policy['method'] != 'platt' or policy['strategy_bias'] or policy['regime_bias']:
        raise InputUnavailable('unsupported calibration policy; source defaults must be explicit')
    if not math.isfinite(raw_probability) or not 0 <= raw_probability <= 1:
        raise InputUnavailable('nonfinite/out-of-range model probability')
    raw = min(1 - 1e-06, max(1e-06, raw_probability))
    value = policy['platt_a'] * math.log(raw / (1 - raw)) + policy['platt_b']
    probability = 1 / (1 + math.exp(-value))
    return round(min(1 - 1e-06, max(1e-06, probability)), 6)

@dataclass(frozen=True)
class ModelPrediction:
    probability_input: ProbabilityInput
    feature_date: date
    row_date: date
    feature_values: dict[str, float]
    feature_hash: str
    artifact_sha256: str
    label_horizon_trading_days: int
    input_version: str
    generated_at: str

    def to_dict(self) -> dict[str, Any]:
        p = self.probability_input
        return {'status': 'research_component_only', 'security_calendar_coverage': 'not_verified_by_model', 'raw_probability': p.raw_probability, 'calibrated_probability': p.calibrated_probability, 'model_version': p.model_version, 'calibration_version': p.calibration_version, 'calibration_validation': 'unverified source-code transform', 'parameter_hash': p.parameter_hash, 'training_end_date_upper_bound': str(p.training_end_date), 'feature_date': str(self.feature_date), 'row_date': str(self.row_date), 'feature_values': dict(self.feature_values), 'feature_hash': self.feature_hash, 'artifact_sha256': self.artifact_sha256, 'label_horizon_trading_days': self.label_horizon_trading_days, 'input_version': self.input_version, 'generated_at': self.generated_at, 'production_eligible': False}

class FrozenXgbModel:
    """Research inference/calibration. Model input and features are supplied by their owner modules."""

    def __init__(self, source: Any, feature_builder: Any):
        self.source = source
        self.feature_builder = feature_builder
        if tuple(source.manifest['feature_names']) != FEATURE_NAMES:
            raise InputUnavailable('inference feature order differs from model source')

    @property
    def manifest(self) -> dict[str, Any]:
        return self.source.manifest

    def infer(self, frame: pd.DataFrame, *, security_id: str, as_of_date: date, decision_time: datetime, evidence: Evidence, parameter_hash: str, adjustment_anchor: date, adjustment_method: str, volume_unit: str, amount_unit: str) -> ModelPrediction:
        identity(security_id)
        if type(as_of_date) is not date or decision_time.utcoffset() is None:
            raise InputUnavailable('model decision requires date and timezone-bearing time')
        if decision_time < datetime.combine(as_of_date, time(15), SHANGHAI):
            raise InputUnavailable('incomplete as-of daily bar')
        if not isinstance(parameter_hash, str) or len(parameter_hash) != 64 or any((c not in '0123456789abcdef' for c in parameter_hash)):
            raise InputUnavailable('explicit full funnel parameter hash required')
        if evidence.observed_date != as_of_date or evidence.available_at.utcoffset() is None or evidence.available_at > decision_time or (not evidence.source) or (not evidence.version):
            raise InputUnavailable('model input evidence unavailable, stale or future')
        if adjustment_anchor != as_of_date or not adjustment_method:
            raise InputUnavailable('explicit as-of QFQ anchor/method required')
        if volume_unit != 'shares' or amount_unit != 'yuan':
            raise InputUnavailable('canonical volume=shares and amount=yuan required')
        training_end = date.fromisoformat(self.manifest['training_end_date_upper_bound'])
        available = datetime.combine(date.fromisoformat(self.manifest['availability_date']), time.max, SHANGHAI)
        if training_end >= as_of_date or available > decision_time:
            raise InputUnavailable('model training/availability crosses decision boundary')
        columns = {'date', 'security_id', 'open', 'high', 'low', 'close', 'volume', 'amount'}
        if not isinstance(frame, pd.DataFrame) or not columns.issubset(frame.columns) or len(frame) < 80:
            raise InputUnavailable('model: at least 80 bars and canonical columns required')
        if not frame.security_id.eq(security_id).all():
            raise InputUnavailable('model: mixed/mismatched security identity')
        days = tuple(frame.date)
        if any((type(d) is not date for d in days)) or tuple(sorted(set(days))) != days or days[-1] != as_of_date:
            raise InputUnavailable('model: duplicate, unsorted, future or stale dates')
        numeric = frame[['open', 'high', 'low', 'close', 'volume', 'amount']]
        if any((not pd.api.types.is_numeric_dtype(numeric[c]) or pd.api.types.is_bool_dtype(numeric[c]) for c in numeric)):
            raise InputUnavailable('model: numeric OHLC/volume/amount required')
        values = numeric.to_numpy(dtype=float)
        if not np.isfinite(values).all() or (values[:, :4] <= 0).any() or (values[:, 4:] < 0).any():
            raise InputUnavailable('model: illegal OHLC/volume/amount')
        if (frame.high < frame[['open', 'close', 'low']].max(axis=1)).any() or (frame.low > frame[['open', 'close', 'high']].min(axis=1)).any():
            raise InputUnavailable('model: OHLC envelope violation')
        factored = self.feature_builder(frame.reset_index(drop=True))
        last = factored.loc[factored.index[-1], list(FEATURE_NAMES)].to_numpy(dtype=float)
        if not np.isfinite(last).all():
            raise InputUnavailable('model: latest t-1 features are incomplete')
        import xgboost as xgb
        model = self.source.load()
        best_iteration = model.attr('best_iteration')
        iterations = (0, int(best_iteration) + 1) if best_iteration is not None else (0, 0)
        raw = float(model.predict(xgb.DMatrix(last.reshape(1, -1), nthread=1), iteration_range=iterations)[0])
        calibrated = calibrate(raw, self.manifest['calibration'])
        feature_values = {key: float(value) for key, value in zip(FEATURE_NAMES, last)}
        feature_hash = sha256(json.dumps(feature_values, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
        output_evidence = Evidence('xgb_model', self.manifest['model_version'] + ':' + feature_hash, as_of_date, max(available, evidence.available_at))
        probability = ProbabilityInput(raw, calibrated, self.manifest['model_version'], self.manifest['calibration']['version'], parameter_hash, training_end, output_evidence)
        return ModelPrediction(probability, days[-2], days[-1], feature_values, feature_hash, self.manifest['artifact_sha256'], self.manifest['label_policy']['horizon'], evidence.version, datetime.now(timezone.utc).isoformat())
