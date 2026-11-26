"""Training dataset/time-split/artifact contracts on deterministic synthetic data."""
from datetime import date, timedelta
import tempfile
import unittest

import numpy as np
import pandas as pd

from tests.QAStrategy.funnel.support import FEATURES, PACKAGES, component

TRAINER = component(PACKAGES, 'QAStrategy', 'trainer')
MODEL_SOURCE = component(PACKAGES, 'QAFetch', 'model').ModelArtifactSource


def synthetic_frame(securities=20, days=280):
    dates = []
    current = date(2025, 1, 2)
    while len(dates) < days:
        if current.weekday() < 5:
            dates.append(current)
        current += timedelta(days=1)
    rows = []
    rng = np.random.default_rng(42)
    for number in range(securities):
        security = f'SH:{600000 + number:06d}'
        close = 10 + number * 0.1
        for index, day in enumerate(dates):
            change = rng.normal(0.0004, 0.018)
            open_price = close * (1 + rng.normal(0, 0.004))
            close = max(1.0, close * (1 + change))
            high = max(open_price, close) * (1 + abs(rng.normal(0, 0.006)))
            low = min(open_price, close) * (1 - abs(rng.normal(0, 0.006)))
            volume = float(100000 + index * 100 + number * 1000)
            rows.append({'security_id': security, 'date': day, 'open': open_price,
                         'high': high, 'low': low, 'close': close,
                         'volume': volume, 'amount': volume * close * 100})
    return pd.DataFrame(rows)


class TrainerTests(unittest.TestCase):
    def test_dataset_and_time_split_do_not_overlap_labels(self):
        frame = synthetic_frame()
        dataset, dates = TRAINER.build_dataset(
            frame, FEATURES.feature_frame, horizon=10, threshold=0.01, min_bars=220)
        self.assertGreater(len(dataset), 1000)
        split = TRAINER.split_dataset(dataset, dates, train_days=180, valid_days=30,
                                      test_days=30, horizon=10, gap_days=10)
        window = split['window']
        self.assertLess(window['train_end'], window['valid_start'])
        self.assertLess(window['valid_end'], window['test_start'])
        valid_pos = {value: index for index, value in enumerate(dates)}[date.fromisoformat(window['valid_start'])]
        self.assertTrue((split['train']['date_pos'] + 10 < valid_pos).all())
        self.assertFalse(split['train']['date'].isin(split['valid']['date']).any())

    def test_train_write_manifest_and_load_artifact(self):
        frame = synthetic_frame()
        dataset, dates = TRAINER.build_dataset(
            frame, FEATURES.feature_frame, horizon=10, threshold=0.01, min_bars=220)
        result = TRAINER.train_model(
            dataset, dates, train_days=180, valid_days=30, test_days=30, horizon=10,
            threshold=0.01, n_estimators=12, max_depth=3, learning_rate=0.05,
            subsample=0.8, colsample_bytree=0.8, reg_alpha=0.1, reg_lambda=1.0,
            early_stopping_rounds=5, n_jobs=1, random_state=7, gap_days=10)
        self.assertIn('test_auc', result['metrics'])
        self.assertEqual(set(result['metrics']['importance']),
                         {'ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx'})
        with tempfile.TemporaryDirectory() as folder:
            artifact = TRAINER.write_artifact(
                result, folder, as_of_date='2026-11-04',
                config={'horizon': 10, 'threshold': 0.01},
                source_commit='fixture', parameter_version='fixture_train_v1')
            self.assertTrue(artifact['manifest_path'].is_file())
            self.assertTrue(artifact['artifact_path'].is_file())
            source = MODEL_SOURCE(artifact['manifest_path'])
            described = source.describe()
            self.assertEqual(described['status'], 'available')
            self.assertEqual(described['model_version'], artifact['model_version'])
            self.assertEqual(described['feature_names'],
                             ['ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx'])


if __name__ == '__main__':
    unittest.main()
