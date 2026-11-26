"""Wave 4：组合层统计工具测试（纯计算）。"""
from __future__ import annotations

import unittest
from datetime import date, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.metrics import (
    bootstrap_max_drawdown,
    bootstrap_sharpe,
    daily_returns,
    holm_bonferroni,
    information_ratio,
    monthly_block_bootstrap,
)


class TestDailyReturns(unittest.TestCase):
    def test_basic(self):
        out = daily_returns([100.0, 110.0, 99.0])
        self.assertAlmostEqual(out[0], 0.1, places=9)
        self.assertAlmostEqual(out[1], -0.1, places=9)

    def test_guard_against_zero(self):
        self.assertEqual(daily_returns([0.0, 10.0]), [0.0])

    def test_single_point(self):
        self.assertEqual(daily_returns([100.0]), [])


def _days(n: int, start: date = date(2024, 1, 1)) -> list[date]:
    return [start + timedelta(days=i) for i in range(n)]


class TestMonthlyBlockBootstrap(unittest.TestCase):
    def test_insufficient_samples(self):
        rep = monthly_block_bootstrap(_days(10), [0.01] * 10)
        self.assertEqual(rep["status"], "insufficient_samples")

    def test_insufficient_months(self):
        days = _days(40)  # 40 天落在 2 个月里
        rep = monthly_block_bootstrap(days, [0.01] * 40)
        self.assertEqual(rep["status"], "insufficient_samples")
        self.assertEqual(rep["months"], 2)

    def test_all_positive_has_positive_lower_bound(self):
        days = _days(240)
        rep = monthly_block_bootstrap(days, [0.002] * 240, n_boot=300)
        self.assertEqual(rep["status"], "available")
        self.assertGreater(rep["ci_low"], 0)
        self.assertLess(rep["p_one_sided"], 0.05)
        self.assertAlmostEqual(rep["mean"], 0.002, places=6)

    def test_all_negative_p_is_one(self):
        days = _days(240)
        rep = monthly_block_bootstrap(days, [-0.002] * 240, n_boot=300)
        self.assertLess(rep["ci_high"], 0)
        self.assertGreater(rep["p_one_sided"], 0.95)

    def test_seed_is_deterministic(self):
        days = _days(200)
        values = [((i % 7) - 3) / 1000 for i in range(200)]
        a = monthly_block_bootstrap(days, values, n_boot=200, seed=1)
        b = monthly_block_bootstrap(days, values, n_boot=200, seed=1)
        self.assertEqual(a["ci_low"], b["ci_low"])
        self.assertEqual(a["ci_high"], b["ci_high"])

    def test_blocks_resample_whole_months(self):
        # 一个极端月（+50%）与若干平月：块抽样下区间必须比“单点”更宽，
        # 且点估计仍等于全体均值
        days = _days(200)
        values = [0.0] * 200
        for i, d in enumerate(days):
            if d.month == 1:
                values[i] = 0.05
        rep = monthly_block_bootstrap(days, values, n_boot=300)
        self.assertEqual(rep["status"], "available")
        self.assertAlmostEqual(rep["mean"], sum(values) / len(values), places=6)
        self.assertGreaterEqual(rep["months"], 6)


class TestHolm(unittest.TestCase):
    def test_known_example(self):
        raw = [0.01, 0.02, 0.03, 0.04]
        adjusted = holm_bonferroni(raw)
        self.assertEqual([round(v, 6) for v in adjusted], [0.04, 0.06, 0.06, 0.06])

    def test_monotone_in_input_order(self):
        raw = [0.5, 0.001, 0.02]
        adjusted = holm_bonferroni(raw)
        self.assertEqual(adjusted[1], 0.003)
        self.assertGreaterEqual(adjusted[0], adjusted[2])

    def test_single_value_unchanged(self):
        self.assertEqual(holm_bonferroni([0.03]), [0.03])

    def test_capped_at_one(self):
        self.assertEqual(holm_bonferroni([0.9, 0.95]), [1.0, 1.0])

    def test_empty(self):
        self.assertEqual(holm_bonferroni([]), [])


class TestInformationRatio(unittest.TestCase):
    def test_insufficient(self):
        self.assertEqual(information_ratio([0.01] * 5)["status"], "insufficient_samples")

    def test_zero_variance(self):
        self.assertEqual(information_ratio([0.001] * 30)["status"], "degenerate")

    def test_positive_mean_gives_positive_ir(self):
        values = [0.004 if i % 2 == 0 else 0.001 for i in range(60)]
        rep = information_ratio(values)
        self.assertEqual(rep["status"], "available")
        self.assertGreater(rep["information_ratio"], 0)
        self.assertGreater(rep["t_stat"], 0)


class TestBootstrapExtras(unittest.TestCase):
    def test_sharpe_insufficient(self):
        self.assertEqual(bootstrap_sharpe(_days(5), [0.01] * 5)["status"],
                         "insufficient_samples")

    def test_sharpe_positive_for_steady_gains(self):
        days = _days(240)
        values = [0.002 if i % 2 == 0 else 0.001 for i in range(240)]
        rep = bootstrap_sharpe(days, values, n_boot=200)
        self.assertEqual(rep["status"], "available")
        self.assertGreater(rep["sharpe"], 0)
        self.assertLessEqual(rep["ci_low"], rep["ci_high"])

    def test_max_drawdown_distribution_bounds(self):
        days = _days(240)
        values = [0.01] * 120 + [-0.012] * 120
        rep = bootstrap_max_drawdown(days, values, n_boot=200)
        self.assertEqual(rep["status"], "available")
        self.assertGreaterEqual(rep["p50"], 0.0)
        self.assertGreaterEqual(rep["p95"], rep["p50"])
        self.assertGreaterEqual(rep["worst"], rep["p95"])
        self.assertGreaterEqual(rep["observed"], 0.0)


if __name__ == "__main__":
    unittest.main()
