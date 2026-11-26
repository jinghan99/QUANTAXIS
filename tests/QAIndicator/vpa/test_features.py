"""Independent hand-calculated feature and causal-pivot checks."""
from dataclasses import replace
import unittest

import numpy as np
import pandas as pd

from tests.QAData.vpa.test_contract import PARAMETERS, fixture, with_bar
from vpa.features import (calculate_features, higher_timeframe_context, prepare_bars,
                          volume_at_price, weekly_trend_series)
from vpa.rules import confirmed_pivots, structure_at


class FeatureTests(unittest.TestCase):
    def test_hand_calculated_last_bar_features(self):
        context, stock = fixture()
        # The preceding 20 ranges are each 1; volume is each 1,000,000.
        stock = with_bar(stock, open=29.0, high=32.0, low=28.0, close=31.0, volume=1500000.0)
        frame = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS)
        row = frame.iloc[-1]
        self.assertAlmostEqual(row.relative_volume, 1.5)
        self.assertAlmostEqual(row.relative_spread, 4.0)
        self.assertAlmostEqual(row.relative_body, 2.0)
        self.assertAlmostEqual(row.body_fraction, 0.5)
        self.assertAlmostEqual(row.upper_wick_fraction, 0.25)
        self.assertAlmostEqual(row.lower_wick_fraction, 0.25)
        self.assertAlmostEqual(row.close_location, 0.75)

    def test_current_volume_and_range_do_not_change_their_baselines(self):
        context, stock = fixture()
        base = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS).iloc[-1]
        changed = with_bar(stock, open=29.0, high=35.0, low=25.0, close=31.0, volume=5000000.0)
        row = calculate_features(prepare_bars(context, changed, PARAMETERS), PARAMETERS).iloc[-1]
        self.assertAlmostEqual(row.relative_volume, 5.0)
        self.assertAlmostEqual(row.relative_spread, 10.0)
        self.assertAlmostEqual(row.atr, base.atr)

    def test_warmup_and_single_price_shapes_are_not_filled(self):
        context, stock = fixture()
        price = float(stock.raw_bars.iloc[-1].close)
        stock = with_bar(stock, open=price, high=price, low=price, close=price)
        frame = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS)
        self.assertTrue(frame.relative_volume.iloc[:20].isna().all())
        self.assertTrue(frame.body_fraction.isna().iloc[-1])
        self.assertTrue(frame.close_location.isna().iloc[-1])
        self.assertTrue(frame.single_price_bar.iloc[-1])
        self.assertEqual(frame.relative_spread.iloc[-1], 0)

    def test_atr_uses_previous_true_ranges_including_gaps(self):
        context, stock = fixture()
        # Introduce one prior bar entirely above the previous bar's close.
        stock = with_bar(stock, index=-2, open=35.0, high=36.0, low=34.0, close=35.0)
        bars = prepare_bars(context, stock, PARAMETERS)
        true_ranges = []
        for index in range(len(bars) - 15, len(bars) - 1):
            row, previous = bars.iloc[index], bars.iloc[index - 1]
            true_ranges.append(max(row.high - row.low, abs(row.high - previous.close), abs(row.low - previous.close)))
        self.assertAlmostEqual(calculate_features(bars, PARAMETERS).iloc[-1].atr,
                               sum(true_ranges) / 14)

    def test_nullable_numeric_input_has_same_features(self):
        context, stock = fixture()
        cols = ["open", "high", "low", "close", "volume", "amount"]
        raw = stock.raw_bars.astype({key: "Float64" for key in cols})
        qfq = stock.qfq_bars.astype({key: "Float64" for key in cols})
        expected = prepare_bars(context, stock, PARAMETERS)
        actual = prepare_bars(context, replace(stock, raw_bars=raw, qfq_bars=qfq), PARAMETERS)
        pd.testing.assert_frame_equal(expected, actual)


class ProfileAndTimeframeTests(unittest.TestCase):
    def test_volume_at_price_is_explicit_ohlcv_approximation(self):
        frame = pd.DataFrame({
            "high": [11.0, 12.0, 13.0], "low": [9.0, 10.0, 11.0],
            "close": [10.0, 11.0, 12.0], "volume": [100.0, 100.0, 100.0],
        })
        profile = volume_at_price(frame, window=3, bins=8)
        self.assertEqual(profile["status"], "available")
        self.assertEqual(profile["method"], "uniform_within_daily_ohlc_range")
        self.assertAlmostEqual(profile["total_volume"], 300.0)
        self.assertEqual(profile["price_low"], 9.0)
        self.assertEqual(profile["price_high"], 13.0)
        self.assertGreaterEqual(profile["value_area"]["low"], 9.0)
        self.assertLessEqual(profile["value_area"]["high"], 13.0)

    def test_sparse_volume_profile_does_not_index_a_missing_bin(self):
        frame = pd.DataFrame({
            "high": [10.0, 14.0], "low": [9.0, 13.0],
            "close": [9.5, 13.5], "volume": [100.0, 100.0],
        })
        profile = volume_at_price(frame, window=2, bins=10)
        self.assertEqual(profile["status"], "available")
        self.assertIn("center", profile["point_of_control"])
        self.assertGreater(profile["point_of_control"]["volume"], 0)

    def test_per_bar_weekly_trend_matches_final_weekly_context(self):
        context, stock = fixture(periods=140)
        features = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS)
        series = weekly_trend_series(features)
        last_date = str(features.iloc[-1]["date"])
        self.assertIn(last_date, series)
        self.assertEqual(series[last_date], higher_timeframe_context(features)["trend"])

    def test_weekly_context_discards_the_incomplete_current_week(self):
        days = tuple(pd.bdate_range(end="2026-10-30", periods=40))
        frame = pd.DataFrame({
            "date": days, "open": [10 + index * 0.1 for index in range(40)],
            "high": [10.5 + index * 0.1 for index in range(40)],
            "low": [9.5 + index * 0.1 for index in range(40)],
            "close": [10 + index * 0.1 for index in range(40)],
            "volume": [1000.0] * 40,
        })
        weekly = higher_timeframe_context(frame)
        self.assertEqual(weekly["status"], "available")
        self.assertEqual(weekly["timeframe"], "W")
        self.assertEqual(weekly["trend"], "up")
        self.assertLess(pd.Timestamp(weekly["last_complete_week"]).date(), days[-1].date())


class PivotTests(unittest.TestCase):
    def test_pivot_is_known_only_after_two_right_bars_and_used_after_confirmation(self):
        context, stock = fixture()
        features = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS)
        # An isolated high at index 50 is only confirmed at 52.
        features.loc[50, "high"] = 40.0
        # The book's isolated high also needs the middle low above both neighbours.
        features.loc[50, "low"] = 31.0
        pivots = confirmed_pivots(features, PARAMETERS)
        point = next(item for item in pivots if item["kind"] == "high" and item["bar_index"] == 50)
        self.assertEqual(point["confirmed_on"], features.iloc[52].date)
        for index in (50, 51, 52):
            structure = structure_at(features, pivots, index, PARAMETERS)
            self.assertNotIn(point, structure["recent_confirmed_pivots"])
        structure = structure_at(features, pivots, 53, PARAMETERS)
        self.assertIn(point, structure["recent_confirmed_pivots"])
        prefix = confirmed_pivots(features.iloc[:52], PARAMETERS)
        self.assertFalse(any(item["bar_index"] == 50 and item["kind"] == "high" for item in prefix))

    def test_plateau_is_not_arbitrarily_resolved_into_a_pivot(self):
        context, stock = fixture()
        bars = prepare_bars(context, stock, PARAMETERS)
        bars.loc[50:51, "high"] = 40.0
        pivots = confirmed_pivots(bars, PARAMETERS)
        self.assertFalse(any(item["bar_index"] in (50, 51) and item["kind"] == "high" for item in pivots))

    def test_future_pivots_cannot_change_an_earlier_structure(self):
        context, stock = fixture()
        features = calculate_features(prepare_bars(context, stock, PARAMETERS), PARAMETERS)
        prefix = features.iloc[:101]
        expected = structure_at(prefix, confirmed_pivots(prefix, PARAMETERS), 100, PARAMETERS)
        changed = features.copy()
        changed.loc[101:, "high"] = 10000
        changed.loc[101:, "low"] = 0.01
        actual = structure_at(changed, confirmed_pivots(changed, PARAMETERS), 100, PARAMETERS)
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
