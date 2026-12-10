"""Backtest execution-timing regression tests (H1)."""
import unittest

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAStrategy.dragon.backtest import run_backtest
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters


def _bar(day, open_, close, high=None, low=None):
    return Bar(day, open_, high if high is not None else max(open_, close) * 1.01,
               low if low is not None else min(open_, close) * 0.99,
               close, 1000.0, 100_000_000.0)


class BacktestTimingTests(unittest.TestCase):
    def test_signal_day_equity_does_not_include_next_open_position(self):
        bars = [
            _bar("2026-01-01", 10, 10),
            _bar("2026-01-02", 10, 10),
            _bar("2026-01-03", 9, 9),
            _bar("2026-01-04", 9, 9),
            _bar("2026-01-05", 9, 9),
        ]
        signals = [
            {"date": "2026-01-02", "kind": "buy", "reason": "test"},
            {"date": "2026-01-04", "kind": "sell", "reason": "test"},
        ]
        result = run_backtest("SH:600000", bars, signals, params=DragonParameters())
        curve = {point["date"]: point for point in result.equity_curve}
        # The buy is executed at 01-03 open; 01-02 must still be all cash.
        self.assertEqual(curve["2026-01-02"]["position_value"], 0)
        self.assertAlmostEqual(curve["2026-01-02"]["equity"], 100_000.0, places=6)
        self.assertGreater(curve["2026-01-03"]["position_value"], 0)
        self.assertLess(curve["2026-01-03"]["equity"], 100_000.0)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0]["entry_date"], "2026-01-03")
        self.assertEqual(result.trades[0]["exit_date"], "2026-01-05")
        self.assertTrue(result.audit["passed"])
        self.assertTrue(result.audit["reconciled"])
        self.assertTrue(result.audit["t_plus_one_ok"])
        self.assertGreater(result.audit["equity_days"], 0)

    def test_limit_up_open_rejects_buy(self):
        bars = [
            _bar("2026-01-01", 10, 10),
            _bar("2026-01-02", 10, 10),
            _bar("2026-01-03", 11, 11, high=11.1, low=10.9),
            _bar("2026-01-04", 11, 11),
        ]
        signals = [{"date": "2026-01-02", "kind": "buy", "reason": "test"}]
        result = run_backtest("SH:600000", bars, signals, params=DragonParameters())
        self.assertEqual(result.trades, [])
        self.assertTrue(any("涨停开盘" in error for error in result.errors))
        self.assertAlmostEqual(result.equity_curve[-1]["equity"], 100_000.0, places=6)

    def test_limit_down_open_rejects_sell(self):
        bars = [
            _bar("2026-01-01", 10, 10),
            _bar("2026-01-02", 10, 10),
            _bar("2026-01-03", 10, 10),
            _bar("2026-01-04", 9, 9.5),
            _bar("2026-01-05", 9.5, 9.5),
        ]
        signals = [
            {"date": "2026-01-01", "kind": "buy", "reason": "test"},
            {"date": "2026-01-03", "kind": "sell", "reason": "test"},
        ]
        result = run_backtest("SH:600000", bars, signals, params=DragonParameters())
        self.assertEqual(result.trades, [])
        self.assertTrue(any("跌停开盘" in error for error in result.errors))
        self.assertIsNotNone(result.open_position)

    def test_max_holding_exit_is_next_open(self):
        bars = [_bar("2026-01-01", 10, 10)]
        for index in range(1, 26):
            bars.append(_bar(f"2026-01-{index + 1:02d}", 10, 10))
        signals = [{"date": "2026-01-01", "kind": "buy", "reason": "test"}]
        params = DragonParameters(max_holding_sessions=5)
        result = run_backtest("SH:600000", bars, signals, params=params)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0]["reason"], "max_holding")
        self.assertGreater(result.trades[0]["exit_date"], result.trades[0]["entry_date"])

    def test_stop_loss_pct_is_configurable(self):
        bars = [
            _bar("2026-01-01", 10, 10),
            _bar("2026-01-02", 10, 10),
            _bar("2026-01-03", 10, 9.4),
            _bar("2026-01-04", 9.4, 9.4),
            _bar("2026-01-05", 9.4, 9.4),
        ]
        signals = [{"date": "2026-01-01", "kind": "buy", "reason": "test"}]
        result = run_backtest("SH:600000", bars, signals,
                              params=DragonParameters(stop_loss_pct=0.05))
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0]["reason"], "stop_loss")


if __name__ == "__main__":
    unittest.main()
