"""M5：RankScanner 单元测试（假 loader / 假引擎，不连库）。"""
from __future__ import annotations

import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan import rank as rank_mod
from QUANTAXIS.QAWebServer.chan.rank import RankScanner


class FakeBar:
    def __init__(self, dt, close):
        self.dt = dt
        self.close = close
        self.idx = 0


class FakeSignal:
    def __init__(self, sig_type, idx, bars, stage="pullback", below_zero=True,
                 touched=True, valid=True):
        self.type = sig_type
        self.dt = bars[idx].dt
        self.dt_confirm = bars[idx].dt
        self.price_trigger = bars[idx].close
        self.price_invalidate = bars[idx].close * 0.95
        self.strength = 0.6
        self.grade = "normal"
        self.evidence = {
            "obs": {
                "trend_stage": {"stage": stage},
                "zero_axis": {"below_zero": below_zero},
                "pullback_zero": {"touched": touched},
            }
        }
        self.valid = valid


class FakeResult:
    def __init__(self, signals):
        self.signals = signals


class FakeEngine:
    results = {}

    def __init__(self, *args, **kwargs):
        pass

    def analyze(self, bars, symbol=None, freq=None):
        return FakeResult(self.results[symbol])


class FakeLoader:
    fail = False
    universe = None

    def __init__(self, *args, **kwargs):
        pass

    def latest_complete_trade_date(self):
        return "2026-11-13"

    def symbols_on(self, trade_date, limit=None):
        return list(self.universe or [])

    def names_for(self, codes):
        return {}

    def load_batch(self, pairs, start, end, adjust="raw"):
        if FakeLoader.fail:
            raise RuntimeError("boom")
        return {row["security_id"]: BARS[row["security_id"]] for row in self.universe}

    def close(self):
        pass


def make_bars(n=300, start_price=10.0, step=0.01):
    base = datetime(2025, 1, 1)
    out = []
    for i in range(n):
        out.append(FakeBar(base + timedelta(days=i), start_price + i * step))
    return out


BARS = {}
RESULTS = {}


def setup_universe(include_b1=True, include_b2=True):
    BARS.clear()
    RESULTS.clear()
    universe = []
    if include_b1:
        bars = make_bars(step=0.02)          # 上涨 → B1 收益为正
        BARS["SH600001"] = bars
        RESULTS["SH600001"] = [
            FakeSignal("B1", i, bars) for i in range(10, 200, 10)
        ] + [FakeSignal("B1", 295, bars)]
        universe.append({"security_id": "SH600001", "market": "SH", "code": "600001",
                         "close": bars[-1].close, "amount": 1e9})
    if include_b2:
        bars = make_bars(step=-0.02)         # 下跌 → B2 收益为负
        BARS["SZ000002"] = bars
        RESULTS["SZ000002"] = [
            FakeSignal("B2", i, bars) for i in range(10, 200, 10)
        ] + [FakeSignal("B2", 295, bars)]
        universe.append({"security_id": "SZ000002", "market": "SZ", "code": "000002",
                         "close": bars[-1].close, "amount": 5e8})
    FakeLoader.universe = universe
    FakeLoader.fail = False
    FakeEngine.results = RESULTS


class TestRankScanner(unittest.TestCase):
    def setUp(self):
        setup_universe()
        # 隔离落盘缓存，避免读到真实扫描结果
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.scanner = RankScanner(
            ttl=60, wait_seconds=0.05, loader_factory=FakeLoader,
            scan_cache_dir=self._tmp.name,
        )
        patcher = mock.patch.object(rank_mod, "ChanEngine", FakeEngine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sorted_by_v2_score(self):
        payload, state = self.scanner.get(horizon=5, window=10, basis="bi")
        self.assertEqual(state, "miss")
        scores = [item["score"] for item in payload["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertGreaterEqual(len(payload["items"]), 1)
        self.assertTrue(all(item["score_model"] == "v2" for item in payload["items"]))
        self.assertIn("grade_v2", payload["items"][0])
        self.assertEqual(payload["meta"]["score_version"], "v2.0")

    def test_cache_hit_and_single_compute(self):
        calls = {"n": 0}
        original = self.scanner._scan

        def counting(*args, **kwargs):
            calls["n"] += 1
            return original(*args, **kwargs)

        self.scanner._scan = counting
        first, state1 = self.scanner.get(horizon=5, window=10)
        second, state2 = self.scanner.get(horizon=5, window=10)
        self.assertEqual(state1, "miss")
        self.assertEqual(state2, "hit")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(first["items"], second["items"])

    def test_bucket_then_type_fallback(self):
        # 候选使用独有 stage → 桶样本不足 → 落到同类型
        self.scannerFake = None
        bars = BARS["SH600001"]
        RESULTS["SH600001"].append(FakeSignal("B1", 296, bars, stage="startup"))
        payload = self.scanner._scan(
            5, 10, "bi", rank_mod.ChanParams(zs_basis="bi"), None,
            time.time(), watch_score=0.0,
        )
        # 同一标的多条候选只保留最高分一条（去重）
        items = [i for i in payload["items"] if i["security_id"] == "SH600001"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertIn(item["basis"], ("signal_type", "base_rate"))
        self.assertGreater(item["sample_size"], 0)

    def test_base_rate_fallback_when_type_sparse(self):
        setup_universe(include_b1=True, include_b2=False)
        bars = BARS["SH600001"]
        # 类型语料仅 2 条 → 桶与类型都不足 → 基准
        RESULTS["SH600001"] = [FakeSignal("B1", 10, bars), FakeSignal("B1", 20, bars),
                              FakeSignal("B1", 295, bars)]
        payload = self.scanner._scan(
            5, 10, "bi", rank_mod.ChanParams(zs_basis="bi"), None,
            time.time(), watch_score=0.0,
        )
        item = payload["items"][0]
        self.assertEqual(item["basis"], "base_rate")

    def test_scanner_delegates_to_strategy_scan(self):
        from QUANTAXIS.QAStrategy.chan.scan import SignalScanner

        self.assertIsInstance(self.scanner._scanner, SignalScanner)
        self.assertEqual(self.scanner._scanner.lookback_days, self.scanner.lookback_days)

    def test_disk_cache_survives_new_scanner(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            first = RankScanner(ttl=60, wait_seconds=0.05, loader_factory=FakeLoader,
                                scan_cache_dir=tmp)
            payload1, state1 = first.get(horizon=5, window=10)
            self.assertEqual(state1, "miss")
            # 新实例（模拟进程重启）读同一落盘缓存，不再扫描
            second = RankScanner(ttl=60, wait_seconds=0.05, loader_factory=FakeLoader,
                                 scan_cache_dir=tmp)
            payload2, state2 = second.get(horizon=5, window=10)
            self.assertEqual(state2, "disk")
            self.assertEqual(payload1["items"], payload2["items"])

    def test_peek_reads_disk_without_scanning(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            first = RankScanner(ttl=60, wait_seconds=0.05, loader_factory=FakeLoader,
                                scan_cache_dir=tmp)
            payload1, _ = first.get(horizon=5, window=10)
            second = RankScanner(ttl=60, wait_seconds=0.05, loader_factory=FakeLoader,
                                 scan_cache_dir=tmp)
            cached, state = second.peek(horizon=5, window=10)
            self.assertEqual(state, "disk")
            self.assertEqual(cached["items"], payload1["items"])

    def test_failed_scan_is_not_cached(self):
        FakeLoader.fail = True
        first, _ = self.scanner.get(horizon=5, window=10)
        self.assertEqual(first["status"], "failed")
        FakeLoader.fail = False
        second, state = self.scanner.get(horizon=5, window=10)
        self.assertEqual(state, "miss")
        self.assertEqual(second["status"], "available")

    def test_empty_universe_is_explicit(self):
        FakeLoader.universe = []
        payload, _ = self.scanner.get(horizon=5, window=10)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["items"], [])


if __name__ == "__main__":
    unittest.main()
