"""逐笔台账与回测对账测试。"""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.audit import (
    audit_backtest, build_ledger, normalize_symbol)
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, run_backtest
from QUANTAXIS.QAStrategy.chan.broker import Trade


def make_bars(closes, symbol="SH600000"):
    bars = []
    for i, close in enumerate(closes):
        bars.append(RawBar(
            symbol=symbol,
            dt=datetime(2024, 1, 1) + timedelta(days=i),
            open=close, high=close, low=close, close=close,
            vol=1000.0, amount=1000.0 * close, freq="D", idx=i,
        ))
    return bars


class FakeSignal:
    def __init__(self, dt, sig_type, invalidate, uid):
        self.dt = dt
        self.type = sig_type
        self.direction = 1 if sig_type.startswith("B") else -1
        self.price_invalidate = invalidate
        self.uid = uid
        self.dt_confirm = dt


class FakeResult:
    def __init__(self, bars, signals):
        self.bars_raw = bars
        self.signals = signals


class TradeAuditTests(unittest.TestCase):
    def test_normalize_symbol(self):
        self.assertEqual(normalize_symbol("SH600000"), "SH:600000")
        self.assertEqual(normalize_symbol("600000"), "SH:600000")
        self.assertEqual(normalize_symbol("000001"), "SZ:000001")
        self.assertEqual(normalize_symbol("920001"), "BJ:920001")
        self.assertEqual(normalize_symbol("SH:600000"), "SH:600000")

    def test_closed_round_trip_reconciles(self):
        bars = make_bars([10, 10, 10, 10, 10, 10])
        buy = FakeSignal(bars[0].dt, "B3", 9.0, "SIG-BUY")
        sell = FakeSignal(bars[2].dt, "S3", 11.0, "SIG-SELL")
        result = run_backtest(FakeResult(bars, [buy, sell]))
        audit = audit_backtest(result, bars, [buy, sell], symbol="SH600000")
        self.assertTrue(audit.passed, audit.to_dict())
        self.assertEqual(audit.closed, 1)
        self.assertEqual(audit.open, 0)
        trip = audit.round_trips[0]
        self.assertEqual(trip.status, "closed")
        self.assertEqual(trip.security_id, "SH:600000")
        self.assertEqual(trip.signal_type, "B3")
        self.assertEqual(trip.signal_uid, "SIG-BUY")
        self.assertEqual(trip.entry_dt, bars[1].dt)
        self.assertEqual(trip.exit_dt, bars[3].dt)
        self.assertEqual(trip.exit_reason, "S3")
        self.assertEqual(trip.holding_days, 2)
        self.assertAlmostEqual(
            trip.pnl,
            (trip.exit_amount - trip.exit_fee) - trip.entry_cost,
            places=4)
        self.assertLess(trip.return_pct, 0)

    def test_open_position_is_ledgered_but_not_in_win_rate(self):
        bars = make_bars([10, 10, 10, 10])
        buy = FakeSignal(bars[0].dt, "B3", 9.0, "SIG-BUY")
        result = run_backtest(FakeResult(bars, [buy]))
        audit = audit_backtest(result, bars, [buy], symbol="600000")
        self.assertTrue(audit.passed, audit.to_dict())
        self.assertEqual(audit.closed, 0)
        self.assertEqual(audit.open, 1)
        self.assertEqual(audit.reported["trade_count"], 0)
        self.assertEqual(audit.reported["win_rate"], 0.0)
        trip = audit.round_trips[0]
        self.assertEqual(trip.status, "open")
        self.assertIsNone(trip.exit_dt)
        self.assertIsNone(trip.pnl)
        self.assertIsNotNone(trip.unrealized_pnl)
        self.assertEqual(trip.mark_price, bars[-1].close)

    def test_stop_loss_exit_reason_and_empty_signal_uid(self):
        bars = make_bars([10, 10, 10, 8.5, 8.5, 8.5])
        buy = FakeSignal(bars[0].dt, "B3", 9.0, "SIG-BUY")
        result = run_backtest(FakeResult(bars, [buy]))
        audit = audit_backtest(result, bars, [buy])
        self.assertTrue(audit.passed, audit.to_dict())
        trip = audit.round_trips[0]
        self.assertEqual(trip.exit_reason, "invalidation_stop")
        self.assertAlmostEqual(trip.exit_stop_price, 9.0, places=4)
        self.assertAlmostEqual(trip.exit_peak_price, 10.0, places=4)
        self.assertEqual(trip.signal_uid, "SIG-BUY")
        self.assertAlmostEqual(
            trip.pnl,
            (trip.exit_amount - trip.exit_fee) - trip.entry_cost,
            places=4)

    def test_profit_factor_infinity_is_json_safe(self):
        bars = make_bars([10, 10, 12, 12, 12, 12])
        buy = FakeSignal(bars[0].dt, "B3", 9.0, "SIG-BUY")
        sell = FakeSignal(bars[2].dt, "S3", 11.0, "SIG-SELL")
        result = run_backtest(FakeResult(bars, [buy, sell]))
        audit = audit_backtest(result, bars, [buy, sell])
        payload = audit.to_dict()
        self.assertIsNone(payload["reported_metrics"]["profit_factor"])
        json.dumps(payload)  # 不得因 inf 抛错
        self.assertTrue(payload["passed"])

    def test_unpaired_sell_is_reported(self):
        bars = make_bars([10, 10, 10])
        result = run_backtest(FakeResult(bars, []))
        result.trades.append(Trade(
            bars[1].dt, "sell", 100, 10.0, 1000.0, 5.0, "S3"))
        trips, issues = build_ledger(result, bars)
        self.assertEqual(trips, [])
        self.assertTrue(any("没有对应的前置买入" in item for item in issues))

    def test_amount_mismatch_is_reported(self):
        bars = make_bars([10, 10, 10, 10])
        buy = FakeSignal(bars[0].dt, "B3", 9.0, "SIG-BUY")
        result = run_backtest(FakeResult(bars, [buy]))
        result.trades[0].amount += 100.0
        audit = audit_backtest(result, bars, [buy])
        self.assertFalse(audit.passed)
        self.assertTrue(any("成交额与价格" in item for item in audit.issues))
        checks = {item["name"]: item["ok"] for item in audit.checks}
        self.assertFalse(checks["fills_paired"])

    def test_unclosed_result_without_trades_is_consistent(self):
        bars = make_bars([10, 10, 10])
        result = run_backtest(FakeResult(bars, []))
        audit = audit_backtest(result, bars)
        self.assertTrue(audit.passed, audit.to_dict())
        self.assertEqual(audit.fills, 0)
        self.assertEqual(audit.closed, 0)
        self.assertEqual(audit.open, 0)
        self.assertEqual(audit.final_equity, audit.initial_cash)


if __name__ == "__main__":
    unittest.main()
