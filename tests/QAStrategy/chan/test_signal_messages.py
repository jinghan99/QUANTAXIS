"""缠论信号消息：投递窗口、严重度与批量读取归一化。"""
from __future__ import annotations

import unittest
from datetime import datetime

from ..chan import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.signals import ChanSignalAnalyzer, build_messages

AS_OF = "2026-11-13"
DATES = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06",
         "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"]


class Bar:
    def __init__(self, text: str, close: float) -> None:
        self.dt = datetime.fromisoformat(text)
        self.close = close
        self.idx = 0
        self.open = self.high = self.low = close
        self.vol = 1000.0
        self.amount = close * 1000.0


class Signal:
    def __init__(self, kind, direction, observed, confirmed, status="confirmed",
                 trigger=10.0, invalidate=9.0):
        self.uid = f"{kind}-{observed}"
        self.type = kind
        self.direction = direction
        self.dt = datetime.fromisoformat(observed)
        self.dt_confirm = datetime.fromisoformat(confirmed) if confirmed else None
        self.price_trigger = trigger
        self.price_invalidate = invalidate
        self.strength = 0.42
        self.grade = "normal"
        self.status = status
        self.evidence = {"obs": {"trend_stage": {"stage": "startup"},
                                 "zero_axis": {"below_zero": True},
                                 "pullback_zero": {"touched": False}}}


class Analysis:
    def __init__(self, signals):
        self.signals = signals
        self.params_hash = "params-hash"


BARS = [Bar(date, 10.0 + index * 0.1) for index, date in enumerate(DATES)]


def describe(signals, lookback=10, pending=5):
    return ChanSignalAnalyzer._describe(
        Analysis(signals), BARS, as_of=AS_OF, lookback_bars=lookback, pending_bars=pending)


class WindowTests(unittest.TestCase):
    def test_keeps_recent_confirmed_and_pending_signals_only(self):
        result = describe([
            Signal("S1", -1, "2026-11-11", "2026-11-12"),      # 最近确认：保留
            Signal("B1", 1, "2026-11-09", "2026-11-10"),       # 3 根前确认：保留
            Signal("B2", 1, "2026-10-01", "2026-10-02"),       # 不在窗口：剔除
            Signal("S2", -1, "2026-11-10", None, status="pending"),   # 待确认：保留
            Signal("S3", -1, "2026-10-20", None, status="pending"),   # 超期待确认：剔除
        ])
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["close"], 10.9)
        # 按观察日排序：B1(11-09) → S2(11-10) → S1(11-11)
        self.assertEqual([item["type"] for item in result["signals"]], ["B1", "S2", "S1"])
        states = {item["type"]: item["state"] for item in result["signals"]}
        self.assertEqual(states, {"B1": "confirmed", "S1": "confirmed", "S2": "pending"})
        self.assertEqual(result["signals"][0]["stage"], "startup")
        self.assertTrue(result["signals"][0]["below_zero"])

    def test_respects_configured_windows(self):
        result = describe([Signal("B1", 1, "2026-11-09", "2026-11-10")], lookback=1)
        self.assertEqual(result["signals"], [])
        reopened = describe([Signal("B1", 1, "2026-11-09", "2026-11-10")], lookback=3)
        self.assertEqual(len(reopened["signals"]), 1)


class MessageTests(unittest.TestCase):
    def test_confirmed_sell_on_position_is_critical(self):
        analysis = describe([Signal("S1", -1, "2026-11-11", "2026-11-12")])
        messages = build_messages("SH:600018", analysis, name="上港集团",
                                  scope="position", as_of=AS_OF, basis="bi")
        self.assertEqual(len(messages), 1)
        message = messages[0]
        self.assertEqual(message.channel, "chan")
        self.assertEqual(message.signal_type, "S1")
        self.assertEqual(message.severity, "critical")
        self.assertEqual(message.confirmed_on, "2026-11-12")
        self.assertIn("已确认", message.title)
        self.assertIn("持仓", message.title)
        self.assertEqual(message.link, "/strategies/chan?security=SH:600018")
        self.assertEqual(message.metrics["price_trigger"], 10.0)
        self.assertEqual(message.source["params_hash"], "params-hash")

    def test_confirmed_buy_on_watchlist_is_info_and_pending_sell_is_warning(self):
        analysis = describe([Signal("B1", 1, "2026-11-11", "2026-11-12"),
                             Signal("S2", -1, "2026-11-10", None, status="pending")])
        messages = {item.signal_type: item for item in build_messages(
            "SH:603986", analysis, name="兆易创新", scope="watchlist", as_of=AS_OF)}
        self.assertEqual(messages["B1"].severity, "info")
        self.assertIn("研究信号", messages["B1"].summary)
        self.assertEqual(messages["S2"].severity, "warning")
        self.assertIsNone(messages["S2"].confirmed_on)
        self.assertEqual(messages["S2"].signal_date, "2026-11-10")

    def test_unknown_signal_type_is_not_delivered(self):
        analysis = describe([Signal("X9", 1, "2026-11-11", "2026-11-12")])
        self.assertEqual(build_messages("SH:600000", analysis, name="",
                                        scope="watchlist", as_of=AS_OF), [])


    def test_drops_invalidated_and_expired_signals(self):
        result = describe([
            Signal("B1", 1, "2026-11-11", "2026-11-12", status="invalidated"),
            Signal("B2", 1, "2026-11-10", "2026-11-11", status="expired"),
            Signal("B3", 1, "2026-11-09", "2026-11-10", status="confirmed"),
        ])
        self.assertEqual([item["type"] for item in result["signals"]], ["B3"])


class AnalyzerTests(unittest.TestCase):
    def test_analyzer_normalizes_batch_keys_and_reports_missing_securities(self):
        class Loader:
            def __init__(self):
                self.closed = False

            def load_batch(self, pairs, start, end):
                return {"SH600018": BARS}

            def load(self, code, start, end, market=None, adjust=None):
                if market == "SH" and code == "600018":
                    return BARS
                raise RuntimeError("missing")

            def close(self):
                self.closed = True

        loader = Loader()
        analyzer = ChanSignalAnalyzer(
            loader_factory=lambda: loader,
            engine_factory=lambda basis: type("Engine", (), {
                "analyze": lambda self, bars, symbol=None, freq=None:
                    Analysis([Signal("S2", -1, "2026-11-10", "2026-11-11")])})(),
            environment="test")

        result = analyzer.analyze(["SH:600018", "SZ:000001"], as_of=AS_OF)
        self.assertTrue(loader.closed)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["items"]["SH:600018"]["status"], "available")
        self.assertEqual(result["items"]["SZ:000001"]["status"], "unavailable")
        self.assertTrue(any("SZ:000001" in note for note in result["notes"]))
        self.assertEqual(result["items"]["SH:600018"]["signals"][0]["type"], "S2")


if __name__ == "__main__":
    unittest.main()
