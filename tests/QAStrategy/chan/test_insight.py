"""缠论洞察（事件/提醒/资金回测/后续概率）测试。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from unittest import mock

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.insight import (
    HORIZONS, InsightUnavailable, build_alerts, build_events, build_insight,
    horizon_probabilities, single_stock_backtest)


def make_bars(count=170, symbol="SH600000"):
    bars = []
    close = 10.0
    start = datetime(2024, 1, 1)
    for index in range(count):
        close = 10.0 + index * 0.041
        bars.append(RawBar(
            symbol=symbol,
            dt=start + timedelta(days=index),
            open=close, high=close * 1.01, low=close * 0.99, close=close,
            vol=100_000.0, amount=close * 100_000.0, freq="D", idx=index,
        ))
    return bars


class FakeSignal:
    def __init__(self, bars, index, sig_type="B1", direction=1, confirm=True,
                 uid=None):
        self.uid = uid or f"SIG-{sig_type}-{index}"
        self.type = sig_type
        self.direction = direction
        self.dt = bars[index].dt
        self.dt_confirm = bars[index].dt if confirm else None
        self.price_trigger = bars[index].close
        self.price_invalidate = bars[index].close * 0.9
        self.strength = 0.7
        self.grade = "strong"
        self.evidence = {"index": index, "zs_uid": "ZS-00001"}
        self.status = "confirmed" if confirm else "pending"


class FakeResult:
    def __init__(self, bars, signals, state="available"):
        self.bars_raw = bars
        self.signals = signals
        self.symbol = bars[0].symbol if bars else ""
        self.state = state
        self.notes = []


class InsightTests(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars()
        self.buy = FakeSignal(self.bars, 10, "B1", 1)
        self.sell = FakeSignal(self.bars, 60, "S1", -1)
        self.result = FakeResult(self.bars, [self.buy, self.sell])

    def test_events_keep_confirmation_and_invalidation(self):
        events = build_events(self.result, self.bars)
        self.assertEqual(len(events), 2)
        buy = events[0]
        self.assertEqual(buy["kind"], "B1")
        self.assertEqual(buy["direction"], "bullish")
        self.assertEqual(buy["status"], "confirmed")
        self.assertEqual(buy["confirmed_on"], self.bars[10].dt.date().isoformat())
        self.assertAlmostEqual(buy["price_invalidate"],
                               self.bars[10].close * 0.9, places=4)
        sell = events[1]
        self.assertEqual(sell["direction"], "bearish")
        self.assertEqual(sell["status"], "confirmed")

    def test_unconfirmed_signal_is_pending(self):
        pending = FakeSignal(self.bars, 165, "B3", 1, confirm=False)
        result = FakeResult(self.bars, [pending])
        events = build_events(result, self.bars)
        self.assertEqual(events[-1]["status"], "pending")
        self.assertIsNone(events[-1]["confirmed_on"])

    def test_invalidated_signal_is_not_reported_confirmed(self):
        self.buy.status = "invalidated"
        events = build_events(self.result, self.bars)
        buy = next(item for item in events if item["event_id"] == self.buy.uid)
        self.assertEqual(buy["status"], "invalidated")
        self.assertEqual(buy["signal_status"], "invalidated")

    def test_expired_signal_is_not_reported_confirmed(self):
        self.buy.status = "expired"
        events = build_events(self.result, self.bars)
        buy = next(item for item in events if item["event_id"] == self.buy.uid)
        self.assertEqual(buy["status"], "expired")

    def test_alerts_include_confirmed_today_and_pending_recent(self):
        confirmed_today = FakeSignal(self.bars, 169, "B3", 1)
        pending_recent = FakeSignal(self.bars, 167, "B2", 1, confirm=False)
        result = FakeResult(self.bars, [confirmed_today, pending_recent])
        events = build_events(result, self.bars)
        alerts = build_alerts(result, self.bars, events)
        kinds = {item["kind"] for item in alerts["items"]}
        self.assertIn("confirmed_buy", kinds)
        self.assertIn("pending_buy", kinds)
        self.assertEqual(alerts["as_of"], self.bars[-1].dt.date().isoformat())
        self.assertTrue(all(item["severity"] in ("info", "warning", "critical")
                            for item in alerts["items"]))

    def test_no_alert_is_explicit(self):
        result = FakeResult(self.bars, [self.buy, self.sell])
        events = build_events(result, self.bars)
        alerts = build_alerts(result, self.bars, events)
        self.assertEqual(alerts["items"], [])
        self.assertIn("无新事件提醒", alerts["summary"])

    def test_open_position_risk_alert(self):
        # 让最后收盘跌破移动止损：构造先高后低的价格，并在高位买入。
        bars = make_bars()
        for index, bar in enumerate(bars):
            if index >= 150:
                bar.close = 8.0
                bar.high = 8.2
                bar.low = 7.8
        buy = FakeSignal(bars, 140, "B1", 1)
        result = FakeResult(bars, [buy])
        backtest = {
            "open_position": {
                "entry_dt": bars[140].dt.isoformat(sep=" "),
                "entry_price": bars[140].close,
                "entry_shares": 1000,
                "signal_uid": buy.uid,
            },
        }
        alerts = build_alerts(result, bars, build_events(result, bars),
                             backtest=backtest, trail_pct=0.08)
        kinds = {item["kind"] for item in alerts["items"]}
        self.assertIn("trailing_stop", kinds)
        self.assertTrue(any(item["severity"] == "critical"
                            for item in alerts["items"]))

    def test_probability_horizons_and_no_lookahead(self):
        signals = [FakeSignal(self.bars, index, "B1", 1)
                   for index in range(10, 150, 5)]
        signals.append(FakeSignal(self.bars, 169, "B1", 1))
        result = FakeResult(self.bars, signals)
        payload = horizon_probabilities(result, self.bars)
        self.assertEqual(payload["as_of"], self.bars[-1].dt.date().isoformat())
        self.assertEqual(set(payload["horizons"]),
                         {str(horizon) for horizon in HORIZONS})
        for horizon in HORIZONS:
            item = payload["horizons"][str(horizon)]
            # 单调上涨序列：条件概率应为 100%，且最新信号自身未成熟、不计入
            self.assertEqual(item["status"], "available")
            self.assertEqual(item["sample_size"], len(signals) - 1)
            self.assertAlmostEqual(item["up_probability"], 1.0)
            self.assertAlmostEqual(item["down_probability"], 0.0)
            self.assertEqual(item["basis"], "signal_type")
        self.assertEqual(payload["signal"]["confirmed_on"],
                         self.bars[169].dt.date().isoformat())

    def test_probability_falls_back_to_base_without_signals(self):
        result = FakeResult(self.bars, [])
        payload = horizon_probabilities(result, self.bars)
        self.assertEqual(payload["status"], "available")
        self.assertIsNone(payload["signal"])
        self.assertEqual(set(payload["horizons"]),
                         {str(horizon) for horizon in HORIZONS})
        for item in payload["horizons"].values():
            self.assertEqual(item["basis"], "base_rate")
            self.assertIsNotNone(item["up_probability"])

    def test_single_stock_backtest_returns_equity_and_trades(self):
        payload = single_stock_backtest(self.result, self.bars, "SH600000")
        self.assertEqual(payload["status"], "available", payload)
        self.assertTrue(payload["audit"]["passed"])
        self.assertGreater(len(payload["equity_curve"]), 100)
        self.assertGreaterEqual(len(payload["trades"]), 1)
        self.assertIn("total_return", payload["metrics"])
        self.assertIsNotNone(payload["benchmark"]["total_return"])
        closed = [trade for trade in payload["trades"]
                  if trade["status"] == "closed"]
        self.assertTrue(closed)
        self.assertLess(closed[0]["entry_dt"], closed[0]["exit_dt"])

    def test_build_insight_requires_minimum_history(self):
        with self.assertRaises(InsightUnavailable):
            build_insight(self.bars[:50], {
                "symbol": "SH600000", "code": "600000", "start": "2024-01-01",
                "end": "2024-06-01", "basis": "bi",
                "stop_mode": "trailing", "trail_pct": 0.08,
            }, "SH600000")

    def test_build_insight_shape(self):
        with mock.patch(
            "QUANTAXIS.QAIndicator.chan.engine.analyze",
            return_value=self.result,
        ):
            payload = build_insight(self.bars, {
                "symbol": "SH600000", "code": "600000", "start": "2024-01-01",
                "end": self.bars[-1].dt.date().isoformat(), "basis": "bi",
                "stop_mode": "trailing", "trail_pct": 0.08,
            }, "SH600000")
        self.assertIn(payload["status"], ("available", "degraded"))
        self.assertEqual(payload["meta"]["history_bars"], len(self.bars))
        self.assertIn("items", payload["events"])
        self.assertIn("items", payload["alerts"])
        self.assertIn("horizons", payload["probability"])
        self.assertIn("equity_curve", payload["backtest"])
        self.assertEqual(payload["meta"]["freq"], "D")


if __name__ == "__main__":
    unittest.main()
