"""ChanVPA 参数契约测试（纯计算，不连库）。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chanvpa.params import (
    B1_SUB_ITEMS,
    B2_SUB_ITEMS,
    B3_SUB_ITEMS,
    DEFAULT_PATH,
    ChanVpaParams,
)


class LoadTests(unittest.TestCase):
    def test_default_snapshot_loads_and_validates(self):
        params = ChanVpaParams.load()
        self.assertEqual(params.version, "chanvpa_score_v1")
        self.assertEqual(params.analysis_window_days, 730)
        self.assertEqual(sum(params.b2_weights), 100)
        self.assertEqual(len(params.b2_weights), len(B2_SUB_ITEMS))
        self.assertEqual(len(params.b1_weights), len(B1_SUB_ITEMS))
        self.assertEqual(len(params.b3_weights), len(B3_SUB_ITEMS))

    def test_snapshot_round_trip(self):
        params = ChanVpaParams.load()
        restored = ChanVpaParams.from_mapping(params.snapshot)
        self.assertEqual(restored, params)
        self.assertEqual(restored.params_hash(), params.params_hash())

    def test_default_path_points_to_v1_file(self):
        self.assertEqual(DEFAULT_PATH.name, "parameters_v1.json")
        self.assertTrue(Path(DEFAULT_PATH).is_file())

    def test_weights_match_documented_tables(self):
        params = ChanVpaParams.load()
        self.assertEqual(params.b1_weights, (20, 10, 10, 15, 15, 15, 15))
        self.assertEqual(params.b2_weights, (20, 10, 15, 10, 10, 20, 5, 10))
        self.assertEqual(params.b3_weights, (15, 15, 15, 10, 15, 10, 10, 10))


class HashTests(unittest.TestCase):
    def test_hash_is_stable_across_instances(self):
        first = ChanVpaParams.load()
        second = ChanVpaParams.load()
        self.assertEqual(first.params_hash(), second.params_hash())
        self.assertEqual(first.hash, first.params_hash())
        self.assertEqual(len(first.params_hash()), 16)

    def test_float_noise_does_not_change_hash(self):
        params = ChanVpaParams.load()
        noisy = params.replace(close_high_location=0.7000000000000001)
        self.assertEqual(noisy.params_hash(), params.params_hash())

    def test_meaningful_change_changes_hash(self):
        params = ChanVpaParams.load()
        changed = params.replace(minimum_rr=2.5)
        self.assertNotEqual(changed.params_hash(), params.params_hash())

    def test_version_is_part_of_hash(self):
        params = ChanVpaParams.load()
        self.assertNotEqual(
            params.replace(version="chanvpa_score_v2").params_hash(),
            params.params_hash(),
        )


class MappingValidationTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(Path(DEFAULT_PATH).read_text(encoding="utf-8"))

    def test_rejects_missing_field(self):
        self.payload.pop("minimum_rr")
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_unknown_field(self):
        self.payload["unexpected_threshold"] = 1.0
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_bad_weight_sum(self):
        self.payload["b2_weights"] = [20, 10, 15, 10, 10, 20, 5, 11]
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_wrong_weight_length(self):
        self.payload["b3_weights"] = [15, 15, 15, 10, 15, 10, 10]
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_non_integer_weight(self):
        self.payload["b1_weights"] = [20.0, 10, 10, 15, 15, 15, 15]
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_empty_version(self):
        self.payload["version"] = "  "
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_inverted_volume_bands(self):
        self.payload["volume_low_ratio"] = 1.6
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_inverted_pullback_bands(self):
        self.payload["pullback_volume_mild"] = 0.4
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_inverted_retrace_bands(self):
        self.payload["retrace_normal"] = 0.7
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_inverted_grade_thresholds(self):
        self.payload["score_b"] = 85.0
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_negative_atr_stop_multiplier(self):
        self.payload["atr_stop_multiplier"] = -0.5
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_too_short_history(self):
        self.payload["minimum_bars"] = 100
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_window_shorter_than_minimum_bars(self):
        self.payload["analysis_window_days"] = 200
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_rejects_unbounded_window(self):
        self.payload["analysis_window_days"] = 3651
        with self.assertRaises(ValueError):
            ChanVpaParams.from_mapping(self.payload)

    def test_window_change_changes_hash(self):
        params = ChanVpaParams.load()
        self.assertNotEqual(
            params.replace(analysis_window_days=365).params_hash(),
            params.params_hash(),
        )


if __name__ == "__main__":
    unittest.main()
