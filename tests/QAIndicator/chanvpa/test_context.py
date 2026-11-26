"""趋势环境测试（纯计算）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from ._fixtures import make_features
from QUANTAXIS.QAIndicator.chanvpa.context import build_trend_context
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams


class TrendContextTests(unittest.TestCase):
    def setUp(self):
        self.params = ChanVpaParams.load()

    def test_rising_series_reports_ma_and_position(self):
        closes = [10.0 + 0.05 * index for index in range(60)]
        context = build_trend_context(make_features(closes), self.params)
        self.assertAlmostEqual(context.close, closes[-1])
        self.assertIsNotNone(context.ma20)
        self.assertIsNotNone(context.ma60)
        self.assertGreater(context.slope20 or 0, 0)
        self.assertGreater(context.position_ratio or 0, 0.9)

    def test_weekly_trend_available_with_enough_history(self):
        closes = [10.0 + 0.05 * index for index in range(45)]
        context = build_trend_context(make_features(closes), self.params)
        self.assertEqual(context.weekly_status, "available")
        self.assertIn(context.weekly_trend, ("up", "down", "range"))
        self.assertGreaterEqual(context.weekly_weeks, 4)

    def test_short_history_marks_weekly_missing(self):
        closes = [10.0 + 0.05 * index for index in range(10)]
        context = build_trend_context(make_features(closes), self.params)
        self.assertEqual(context.weekly_status, "missing")
        self.assertIsNone(context.weekly_trend)
        self.assertIsNone(context.ma20)

    def test_empty_frame_rejected(self):
        with self.assertRaises(ValueError):
            build_trend_context(make_features([10.0]).iloc[0:0], self.params)


if __name__ == "__main__":
    unittest.main()
