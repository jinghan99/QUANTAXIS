"""Wave 6：扫描编排（QAStrategy/chan/scan.py）测试（假 loader / 假引擎）。"""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAStrategy.chan.scan import SignalScanner

BARS = {}
RESULTS = {}


class FakeBar:
    def __init__(self, dt, close):
        self.dt = dt
        self.open = close
        self.high = close
        self.low = close
        self.close = close
        self.amount = 1e9
        self.idx = 0


class FakeSignal:
    def __init__(self, sig_type, index, bars, stage=None):
        self.type = sig_type
        self.dt = bars[index].dt
        self.dt_confirm = bars[index].dt
        self.price_trigger = bars[index].close
        self.price_invalidate = bars[index].close * 0.95
        self.strength = 0.6
        self.grade = "A"
        self.evidence = {"obs": {
            "trend_stage": {"stage": stage or "startup"},
            "zero_axis": {"below_zero": True},
            "pullback_zero": {"touched": True},
        }}


class FakeResult:
    def __init__(self, signals):
        self.signals = signals


class FakeEngine:
    def __init__(self, params):
        self.params = params

    def analyze(self, bars, symbol=None, freq=None):
        return FakeResult(RESULTS[symbol])


class FakeLoader:
    universe = []

    def __init__(self, *args, **kwargs):
        pass

    def latest_complete_trade_date(self):
        return "2026-11-13"

    def symbols_on(self, trade_date, limit=None):
        return list(self.universe)

    def names_for(self, codes):
        return {code: f"名称{code}" for code in codes}

    def load_batch(self, pairs, start, end, adjust="raw"):
        return {f"{m}{c}": BARS[f"{m}{c}"] for m, c in pairs if f"{m}{c}" in BARS}

    def close(self):
        pass


def make_bars(n=300, step=0.02):
    start = datetime(2025, 1, 1)
    return [
        FakeBar(start + timedelta(days=i), 10.0 + i * step) for i in range(n)
    ]


def build_universe():
    BARS.clear()
    RESULTS.clear()
    bars = make_bars()
    BARS["SH600001"] = bars
    RESULTS["SH600001"] = [FakeSignal("B1", i, bars) for i in range(10, 200, 10)]
    FakeLoader.universe = [{
        "security_id": "SH600001", "market": "SH", "code": "600001",
        "close": bars[-1].close, "amount": 1e9,
    }]


class TestSignalScanner(unittest.TestCase):
    def setUp(self):
        build_universe()
        self.scanner = SignalScanner(
            loader_factory=FakeLoader,
            engine_factory=lambda params: FakeEngine(params),
        )

    def _scan(self, **kwargs):
        return self.scanner.scan(
            horizon=5, window=10, basis="bi", params=ChanParams(),
            universe_limit=None, started=None, **kwargs
        )

    def test_returns_payload_and_pooled(self):
        payload, pooled = self._scan()
        self.assertEqual(payload["status"], "available")
        self.assertGreater(payload["meta"]["covered"], 0)
        self.assertIn(5, pooled)
        self.assertGreater(pooled[5]["base"]["sample_size"], 0)

    def test_pooled_covers_all_horizons(self):
        _, pooled = self._scan()
        self.assertEqual(sorted(pooled), [1, 3, 5, 10, 20])

    def test_score_model_is_v2(self):
        payload, _ = self._scan()
        self.assertEqual(payload["meta"]["score_model"], "score_v2")
        self.assertEqual(payload["meta"]["score_version"], "v2.0")
        self.assertTrue(all(i["score_model"] == "v2" for i in payload["items"]))
        self.assertTrue(all("grade_v2" in i for i in payload["items"]))

    def test_max_buy_cap_applied(self):
        payload, _ = self._scan(max_buy=1)
        self.assertEqual(payload["meta"]["max_buy"], 1)
        self.assertLessEqual(payload["meta"]["boards"]["buy"], 1)

    def test_dedupes_same_symbol_keeps_best(self):
        # 同一标的：窗口内 B1 + 当日趋势延续 T4 → 只保留一条
        RESULTS["SH600001"].append(FakeSignal("B1", 295, BARS["SH600001"]))
        payload, _ = self._scan(watch_score=0.0, buy_score=101.0)
        symbols = [i["security_id"] for i in payload["items"]]
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertGreaterEqual(payload["meta"].get("duplicates_removed", 0), 1)

    def test_meta_reports_v2_thresholds(self):
        payload, _ = self._scan()
        self.assertEqual(payload["meta"]["thresholds"], {"buy_score": 75.0, "watch_score": 50.0})
        self.assertEqual(payload["meta"]["score_basis"], None) if "score_basis" in payload["meta"] else None
        self.assertIn("minute_data", payload["meta"])
        self.assertEqual(payload["meta"]["minute_window_days"], 180)

    def test_empty_universe_is_unavailable(self):
        FakeLoader.universe = []
        payload, pooled = self._scan()
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(pooled, {})

    def test_batch_failure_is_failed(self):
        class BrokenLoader(FakeLoader):
            def load_batch(self, pairs, start, end, adjust="raw"):
                raise RuntimeError("boom")

        scanner = SignalScanner(
            loader_factory=BrokenLoader,
            engine_factory=lambda params: FakeEngine(params),
        )
        payload, pooled = scanner.scan(
            horizon=5, window=10, basis="bi", params=ChanParams(),
            universe_limit=None, started=None,
        )
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(pooled, {})


if __name__ == "__main__":
    unittest.main()
