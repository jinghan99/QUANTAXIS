"""Frozen artifact and formula parity. Constructed fixtures are not market evidence."""
import ast
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
import importlib
import json
import math
from pathlib import Path
import shutil
import tempfile
import unittest
import numpy as np
import pandas as pd
from .support import PACKAGES, ROOT, PARAMETERS, DAY, INDICATORS, FEATURES, InputUnavailable, context, evidence, stock
from run._funnel_packages import component
MODEL_SOURCE = component(PACKAGES, 'QAFetch', 'model')
MODEL = component(PACKAGES, 'QAStrategy', 'model')
SOURCE = ROOT.parent / 'thousand-stock-strategies/backend/src'

class ModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.source = MODEL_SOURCE.ModelArtifactSource()
        cls.model = MODEL.FrozenXgbModel(cls.source, FEATURES.feature_frame)

    def infer(self, frame=None, **changes):
        kwargs = dict(security_id='SH:600000', as_of_date=DAY, decision_time=context().decision_time, evidence=evidence(), parameter_hash=PARAMETERS.hash, adjustment_anchor=DAY, adjustment_method='contract_fixture_only', volume_unit='shares', amount_unit='yuan')
        kwargs.update(changes)
        return self.model.infer(stock().qfq_bars if frame is None else frame, **kwargs)

    def test_native_prediction_matches_source_classifier_early_stopping(self):
        import xgboost as xgb
        frame = stock().qfq_bars
        feature = FEATURES.feature_frame(frame).iloc[-1][list(FEATURES.FEATURE_NAMES)].to_numpy(dtype=float)
        classifier = xgb.XGBClassifier(n_jobs=1)
        classifier.load_model(self.source.path.parent / self.source.manifest['artifact_file'])
        expected = float(classifier.predict_proba(feature.reshape(1, -1))[0, 1])
        actual = self.infer(frame)
        self.assertAlmostEqual(actual.probability_input.raw_probability, expected, places=7)
        self.assertEqual(actual.feature_date, frame.date.iloc[-2])
        self.assertEqual(actual.row_date, DAY)
        self.assertEqual(actual.label_horizon_trading_days, 10)
        self.assertFalse(actual.to_dict()['production_eligible'])
        self.assertEqual(actual.to_dict()['security_calendar_coverage'], 'not_verified_by_model')
        json.dumps(actual.to_dict(), allow_nan=False)

    def test_current_bar_changes_do_not_leak_into_t_minus_1_features(self):
        one = stock().qfq_bars
        two = one.copy()
        two.loc[two.index[-1], 'close'] += 0.01
        two.loc[two.index[-1], 'volume'] *= 2
        a, b = (self.infer(one), self.infer(two))
        self.assertEqual(a.feature_hash, b.feature_hash)
        self.assertEqual(a.probability_input.raw_probability, b.probability_input.raw_probability)

    def test_bad_date_identity_units_or_missing_features_are_rejected(self):
        base = stock().qfq_bars
        bad_identity = base.copy()
        bad_identity.loc[bad_identity.index[-1], 'security_id'] = 'SZ:000001'
        zero_volume = base.copy()
        zero_volume.loc[zero_volume.index[-30:], 'volume'] = 0
        for frame in (base.iloc[:-1], base.iloc[::-1], pd.concat([base, base.tail(1)]), bad_identity, zero_volume, base.tail(79)):
            with self.subTest(bars=len(frame)), self.assertRaises(InputUnavailable):
                self.infer(frame)
        for changes in ({'volume_unit': 'hands'}, {'parameter_hash': 'unknown'}, {'evidence': replace(evidence(), available_at=context().decision_time + timedelta(seconds=1))}):
            with self.subTest(changes=changes), self.assertRaises(InputUnavailable):
                self.infer(**changes)

    @unittest.skipUnless(SOURCE.is_dir(), 'source checkout absent; calibration parity not verified')
    def test_explicit_calibration_matches_source_code(self):
        path = SOURCE / 'domain/signal/probability_calibration.py'
        nodes = [n for n in ast.parse(path.read_text(encoding='utf-8')).body if isinstance(n, ast.FunctionDef)]
        namespace = dict(math=math)
        exec(compile('from __future__ import annotations\n' + ast.unparse(ast.Module(body=nodes, type_ignores=[])), str(path), 'exec'), namespace)
        policy = self.source.manifest['calibration']
        for raw in (0, 0.1, 0.5, 0.9, 1):
            self.assertEqual(MODEL.calibrate(raw, policy), namespace['calibrate_probability'](raw, config=policy)['calibrated_prob'])
if __name__ == '__main__':
    unittest.main()
