"""Train and register a time-split XGBoost model from Mongo funnel bars."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run._bootstrap import configure_console, load_database_uri
from run._funnel_packages import component, load_funnel_packages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', required=True, help='Scan date the model must be available before')
    parser.add_argument('--bar-snapshot-id')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--output-dir', type=Path,
                        default=ROOT / 'QUANTAXIS/QAFetch/funnel/models')
    parser.add_argument('--train-days', type=int, default=180)
    parser.add_argument('--valid-days', type=int, default=30)
    parser.add_argument('--test-days', type=int, default=30)
    parser.add_argument('--gap-days', type=int, default=10)
    parser.add_argument('--horizon', type=int, default=10)
    parser.add_argument('--threshold', type=float, default=0.01)
    parser.add_argument('--min-bars', type=int, default=220)
    parser.add_argument('--limit', type=int, default=0, help='bounded universe for smoke tests')
    parser.add_argument('--n-estimators', type=int, default=300)
    parser.add_argument('--max-depth', type=int, default=4)
    parser.add_argument('--learning-rate', type=float, default=0.03)
    parser.add_argument('--subsample', type=float, default=0.8)
    parser.add_argument('--colsample-bytree', type=float, default=0.6)
    parser.add_argument('--reg-alpha', type=float, default=0.1)
    parser.add_argument('--reg-lambda', type=float, default=1.0)
    parser.add_argument('--early-stopping-rounds', type=int, default=30)
    parser.add_argument('--n-jobs', type=int, default=4)
    parser.add_argument('--random-state', type=int, default=42)
    parser.add_argument('--training-run-id')
    parser.add_argument('--activate', action='store_true')
    args = parser.parse_args()
    configure_console()

    packages = load_funnel_packages()
    TrainingSource = component(packages, 'QAFetch', 'training_source').FunnelTrainingSource
    Trainer = component(packages, 'QAStrategy', 'trainer')
    FeatureBuilder = component(packages, 'QAIndicator', 'features').feature_frame
    ModelRegistry = component(packages, 'QASU', 'model_registry').ModelRegistry
    from pymongo import MongoClient

    client = MongoClient(load_database_uri(args.database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=600000,
                         appname='quantaxis-xgb-trainer')
    registry = ModelRegistry(client.quantaxis)
    registry.initialize()
    registry.ensure_default()
    training_run_id = args.training_run_id or ('xgb_train_' + uuid4().hex[:20])
    if registry.training_run(training_run_id) is None:
        initial = {key: value for key, value in vars(args).items()}
        initial['output_dir'] = str(args.output_dir)
        initial['database_config'] = str(args.database_config) if args.database_config else None
        registry.start_training(training_run_id, initial)
    registry.update_training(training_run_id, status='running', phase='loading')
    try:
        source = TrainingSource(client.quantaxis)
        snapshot = source.snapshot(args.as_of, args.bar_snapshot_id)
        snapshot_id = str(snapshot['_id'])
        end_date = source.latest_date_before(snapshot_id, args.as_of)
        registry.update_training(training_run_id, phase='loading_bars',
                                 snapshot_id=snapshot_id, data_end_date=end_date)
        frame = source.load_frame(snapshot_id, end_date=end_date, limit=args.limit,
                                  min_bars=args.min_bars)
        registry.update_training(training_run_id, phase='features', rows=len(frame),
                                 securities=int(frame['security_id'].nunique()))
        dataset, dates = Trainer.build_dataset(
            frame, FeatureBuilder, horizon=args.horizon, threshold=args.threshold,
            min_bars=args.min_bars)
        registry.update_training(training_run_id, phase='training', rows=len(dataset),
                                 dates=len(dates))
        config = {
            'as_of': args.as_of, 'snapshot_id': snapshot_id, 'end_date': end_date,
            'train_days': args.train_days, 'valid_days': args.valid_days,
            'test_days': args.test_days, 'gap_days': args.gap_days,
            'horizon': args.horizon, 'threshold': args.threshold,
            'min_bars': args.min_bars, 'n_estimators': args.n_estimators,
            'max_depth': args.max_depth, 'learning_rate': args.learning_rate,
            'subsample': args.subsample, 'colsample_bytree': args.colsample_bytree,
            'reg_alpha': args.reg_alpha, 'reg_lambda': args.reg_lambda,
            'early_stopping_rounds': args.early_stopping_rounds,
            'random_state': args.random_state,
        }
        result = Trainer.train_model(
            dataset, dates, train_days=args.train_days, valid_days=args.valid_days,
            test_days=args.test_days, horizon=args.horizon, threshold=args.threshold,
            n_estimators=args.n_estimators, max_depth=args.max_depth,
            learning_rate=args.learning_rate, subsample=args.subsample,
            colsample_bytree=args.colsample_bytree, reg_alpha=args.reg_alpha,
            reg_lambda=args.reg_lambda, early_stopping_rounds=args.early_stopping_rounds,
            n_jobs=args.n_jobs, random_state=args.random_state, gap_days=args.gap_days)
        artifact = Trainer.write_artifact(
            result, args.output_dir, as_of_date=args.as_of, config=config,
            source_commit=Trainer._commit(ROOT), parameter_version='qa_funnel_xgb_train_v1',
            activate=args.activate)
        registry.register(artifact['manifest'], manifest_path=artifact['manifest_path'],
                          artifact_path=artifact['artifact_path'], metrics=artifact['metrics'],
                          activate=args.activate)
        registry.finish_training(
            training_run_id, status='success', phase='finished',
            model_version=artifact['model_version'], metrics=artifact['metrics'],
            manifest_path=str(artifact['manifest_path']),
            artifact_path=str(artifact['artifact_path']))
        print(json.dumps({
            'status': 'success', 'training_run_id': training_run_id,
            'model_version': artifact['model_version'],
            'artifact_sha256': artifact['artifact_sha256'],
            'manifest_path': str(artifact['manifest_path']),
            'metrics': artifact['metrics'], 'activated': args.activate,
        }, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        registry.finish_training(training_run_id, status='failed', phase='failed',
                                 error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
