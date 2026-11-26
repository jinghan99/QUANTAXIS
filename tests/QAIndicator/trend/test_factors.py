"""Hand-calculated factor tests for the trend ranking boards."""
import math
import unittest

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAIndicator.trend.factors import (compute_factor1,
                                                 compute_factor2,
                                                 compute_factor3,
                                                 compute_factors, ema_next,
                                                 linear_slope_r2,
                                                 percent_ranks,
                                                 winsorize)
from QUANTAXIS.QAStrategy.trend.params import LAUNCH_20, LONG_60


class FactorTests(unittest.TestCase):
    def test_log_linear_prices_have_unit_r2_and_expected_slope(self):
        closes = [math.exp(0.01 * index) for index in range(60)]
        result = compute_factor1(closes, 60, 54)
        self.assertAlmostEqual(result["slope"], 0.01, places=10)
        self.assertAlmostEqual(result["r2"], 1.0, places=10)
        self.assertAlmostEqual(result["slope_annual"], 2.5, places=10)
        self.assertAlmostEqual(result["f1"], 2.5, places=10)

    def test_annual_slope_is_clipped_but_raw_is_kept(self):
        closes = [math.exp(0.02 * index) for index in range(60)]
        result = compute_factor1(closes, 60, 54)
        self.assertAlmostEqual(result["slope_annual_raw"], 5.0, places=10)
        self.assertAlmostEqual(result["slope_annual"], 3.0, places=10)
        self.assertAlmostEqual(result["f1"], 3.0, places=10)

    def test_flat_prices_have_zero_factor1(self):
        result = compute_factor1([10.0] * 60, 60, 54)
        self.assertEqual(result["r2"], 0.0)
        self.assertEqual(result["f1"], 0.0)
        self.assertEqual(linear_slope_r2([10.0] * 10), (0.0, 0.0))

    def test_short_window_uses_only_the_last_n_bars(self):
        closes = [math.exp(0.001 * index) for index in range(80)]
        long_result = compute_factor1(closes, 60, 54)
        short_result = compute_factor1(closes, 20, 18)
        self.assertAlmostEqual(long_result["slope"], 0.001, places=10)
        self.assertAlmostEqual(short_result["slope"], 0.001, places=10)

    def test_efficiency_ratio_is_signed_and_bounded(self):
        up = [math.exp(0.01 * index) for index in range(61)]
        down = [math.exp(-0.01 * index) for index in range(61)]
        zigzag = [10.0, 11.0] * 30 + [10.0]
        self.assertAlmostEqual(compute_factor2(up, 60)["f2"], 1.0, places=10)
        self.assertAlmostEqual(compute_factor2(down, 60)["f2"], -1.0, places=10)
        self.assertLess(compute_factor2(zigzag, 60)["er"], 0.2)
        flat = compute_factor2([10.0] * 61, 60)
        self.assertEqual(flat["er"], 0.0)
        self.assertEqual(flat["f2"], 0.0)

    def test_ma_structure_long_and_launch(self):
        rising = [10.0 + 0.1 * index for index in range(65)]
        long_result = compute_factor3(rising, LONG_60)
        self.assertEqual(long_result["ma_points"], 4)
        self.assertEqual(long_result["ma_score"], 1.0)
        self.assertGreater(long_result["ma60"], 0)

        launch_rising = [10.0 + 0.1 * index for index in range(25)]
        launch_result = compute_factor3(launch_rising, LAUNCH_20)
        self.assertEqual(launch_result["ma_points"], 4)
        self.assertEqual(launch_result["ma_score"], 1.0)
        self.assertIsNone(launch_result["ma60"])

    def test_insufficient_bars_are_not_scored(self):
        self.assertIsNone(compute_factor1([10.0] * 10, 20, 18))
        self.assertIsNone(compute_factor3([10.0] * 24, LAUNCH_20))
        factors, reason = compute_factors([10.0] * 24, LAUNCH_20)
        self.assertIsNone(factors)
        self.assertEqual(reason, "insufficient_bars")

    def test_percentile_ranks_average_ties(self):
        self.assertEqual(percent_ranks([10.0, 20.0, 30.0]), [0.0, 0.5, 1.0])
        self.assertEqual(percent_ranks([10.0, 10.0, 20.0]), [0.25, 0.25, 1.0])
        self.assertEqual(percent_ranks([10.0, 10.0]), [0.5, 0.5])
        self.assertEqual(percent_ranks([10.0]), [0.5])
        self.assertEqual(percent_ranks([]), [])

    def test_winsorize_clips_extremes(self):
        values = [0.0] * 98 + [-100.0, 100.0]
        clipped = winsorize(values, 0.01, 0.99)
        self.assertGreater(clipped[98], -100.0)
        self.assertLess(clipped[99], 100.0)

    def test_ema_next(self):
        self.assertEqual(ema_next(None, 80.0, 0.5), 80.0)
        self.assertEqual(ema_next(80.0, 90.0, 0.5), 85.0)


if __name__ == "__main__":
    unittest.main()
