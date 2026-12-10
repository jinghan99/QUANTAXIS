"""信号榜服务测试（假加载器 + 假引擎，不连库）。"""
from __future__ import annotations

import threading
import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
import QUANTAXIS.QAWebServer.chan.hot as hot
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.engine import ChanResult
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAIndicator.chan.signals import Signal
from QUANTAXIS.QAFetch.chan.loader import DataUnavailable


def bars(n=80, code="SH600000"):
    start = datetime(2024, 1, 1)
    return [
        RawBar(code, start + timedelta(days=i), 10, 10.2, 9.8, 10, 1e5, 1e6, "D", i)
        for i in range(n)
    ]


class FakeEngine:
    fail_for = set()

    def __init__(self, params):
        self.params = params

    def analyze(self, bars_list, symbol=None, freq=None):
        code = symbol or bars_list[0].symbol
        if code in FakeEngine.fail_for:
            raise RuntimeError("engine boom")
        last = bars_list[-1].dt
        signals = [
            Signal(
                uid=f"{code}-B1",
                type="B1",
                direction=1,
                freq="D",
                dt=last - timedelta(days=2),
                price_trigger=10.0,
                price_invalidate=9.0,
                strength=0.7,
                grade="strong",
                dt_confirm=last - timedelta(days=1),
            )
        ]
        return ChanResult(
            symbol=code, freq="D", params=self.params, params_hash="x",
            bars_raw=bars_list, bars=[], fxs=[], bis=[], xds=[], zs_list=[],
            trends=[], signals=signals, hist=[],
        )


class FakeLoader:
    universe = [
        {"security_id": "SH600000", "code": "600000", "market": "SH",
         "name": "浦发银行", "avg_amount": 9e8, "last_close": 10.0,
         "last_date": "2024-03-19", "bars": 40},
    ]
    raise_for = set()

    def top_by_turnover(self, days=20, limit=120):
        return self.universe[:limit]

    def load(self, code, start, end, market=None):
        if code in FakeLoader.raise_for:
            raise DataUnavailable(f"{code} 无数据")
        return bars(code=f"{market}{code}")

    def load_batch(self, symbols, start, end, adjust="raw"):
        out = {}
        for market, code in symbols:
            if code in FakeLoader.raise_for:
                continue
            out[f"{market}{code}"] = bars(code=f"{market}{code}")
        return out

    def close(self):
        pass


class TestHotScanner(unittest.TestCase):
    def setUp(self):
        self._orig_engine = hot.ChanEngine
        hot.ChanEngine = FakeEngine
        FakeLoader.universe = [
            {"security_id": "SH600000", "code": "600000", "market": "SH",
             "name": "浦发银行", "avg_amount": 9e8, "last_close": 10.0,
             "last_date": "2024-03-19", "bars": 40},
        ]
        FakeLoader.raise_for = set()
        FakeEngine.fail_for = set()

    def tearDown(self):
        hot.ChanEngine = self._orig_engine

    def _scanner(self, ttl=900):
        return hot.HotScanner(ttl=ttl, loader_factory=FakeLoader)

    def test_scan_returns_ranked_items(self):
        payload, state = self._scanner().get(limit=10, window=10)
        self.assertEqual(state, "miss")
        self.assertEqual(payload["status"], "available")
        self.assertEqual(payload["meta"]["covered"], 1)
        self.assertEqual(payload["items"][0]["name"], "浦发银行")
        self.assertEqual(payload["items"][0]["signal_type"], "B1")

    def test_cache_hit(self):
        sc = self._scanner()
        sc.get(limit=10)
        payload, state = sc.get(limit=10)
        self.assertEqual(state, "hit")
        self.assertEqual(payload["meta"]["covered"], 1)

    def test_empty_universe_is_unavailable(self):
        FakeLoader.universe = []
        payload, _ = self._scanner().get(limit=10)
        self.assertEqual(payload["status"], "unavailable")
        self.assertTrue(payload["meta"]["notes"])

    def test_missing_bars_recorded_as_failure(self):
        FakeLoader.raise_for = {"600000"}
        payload, _ = self._scanner().get(limit=10)
        self.assertEqual(payload["meta"]["failed"], 1)
        self.assertEqual(payload["meta"]["covered"], 0)
        self.assertTrue(payload["meta"]["failures"])

    def test_engine_error_recorded(self):
        FakeEngine.fail_for = {"SH600000"}
        payload, _ = self._scanner().get(limit=10)
        self.assertEqual(payload["meta"]["failed"], 1)

    def test_warming_payload_shape(self):
        payload = self._scanner().warming_payload(limit=10, window=5)
        self.assertEqual(payload["status"], "warming")
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["meta"]["window"], 5)
        self.assertTrue(payload["meta"]["notes"])

    def test_single_flight_second_caller_waits(self):
        gate = threading.Event()
        seen = {"calls": 0}

        class SlowLoader(FakeLoader):
            def top_by_turnover(self, days=20, limit=120):
                seen["calls"] += 1
                gate.wait(timeout=5)
                return FakeLoader.universe

        sc = hot.HotScanner(ttl=900, loader_factory=SlowLoader)
        results = []

        def worker():
            results.append(sc.get(limit=10, wait_seconds=5)[1])

        first = threading.Thread(target=worker)
        first.start()
        second = threading.Thread(target=worker)
        second.start()
        # 让两个线程都进入 hot.get 后再放行
        threading.Event().wait(0.2)
        gate.set()
        first.join(timeout=5)
        second.join(timeout=5)
        self.assertEqual(seen["calls"], 1)
        self.assertIn("hit", results)
        self.assertIn("miss", results)

    def test_ttl_zero_recomputes(self):
        sc = self._scanner(ttl=0)
        sc.get(limit=10)
        _, state = sc.get(limit=10)
        self.assertEqual(state, "miss")


class HotHandlerStatusTests(unittest.TestCase):
    """warming 是中间态，必须用 202 表达，不能作为失败返回 503。"""

    def _call(self, payload, cache_state):
        import asyncio
        from unittest import mock

        from QUANTAXIS.QAWebServer import chanhandler

        class _Scanner:
            def get(self, limit, window, basis):
                return dict(payload), cache_state

        class _Request:
            def __init__(self):
                self.arguments = {}

        handler = chanhandler.ChanHotHandler.__new__(chanhandler.ChanHotHandler)
        handler.request = _Request()
        handler.status = None
        handler.headers = {}
        handler.body = None
        handler.set_status = lambda value: setattr(handler, "status", value)
        handler.set_header = lambda key, value: handler.headers.__setitem__(key, value)
        handler.write = lambda body: setattr(handler, "body", body)
        # 直接实例化时没有 tornado 的 request 解析，按默认值返回即可。
        handler.get_argument = lambda name, default=None: default
        with mock.patch.object(chanhandler, "HOT_SCANNER", _Scanner()), \
                mock.patch.object(chanhandler, "HOT_EXECUTOR", None):
            asyncio.run(handler.get())
        return handler.status

    def test_warming_is_accepted_not_failed(self):
        status = self._call({"status": "warming", "meta": {"cache": "warming"}}, "warming")
        self.assertEqual(status, 202)

    def test_available_is_ok(self):
        status = self._call({"status": "available", "meta": {"cache": "fresh"}}, "fresh")
        self.assertEqual(status, 200)

    def test_failed_stays_unavailable(self):
        status = self._call({"status": "failed", "meta": {"cache": "fresh"}}, "fresh")
        self.assertEqual(status, 503)


class HotScannerTimeoutTests(unittest.TestCase):
    """冷缓存下成交换手查询超时是可重试中间态，必须返回 warming 而不是失败。"""

    def test_turnover_timeout_degrades_to_warming(self):
        from pymongo.errors import ExecutionTimeout

        class _TimeoutLoader:
            def top_by_turnover(self, days, limit):
                raise ExecutionTimeout("operation exceeded time limit")

            def close(self):
                pass

        scanner = hot.HotScanner(loader_factory=lambda: _TimeoutLoader())
        payload, state = scanner.get(limit=10, window=5)
        self.assertEqual(payload["status"], "warming")
        self.assertEqual(state, "miss")
        # 超时结果不得进入缓存，避免把一次慢查询固化成 15 分钟的空榜。
        self.assertIsNone(scanner._cache.get((10, 5, "bi", hot.ChanParams(zs_basis="bi").params_hash())))

    def test_default_loader_budget_is_not_the_20s_default(self):
        scanner = hot.HotScanner()
        self.assertGreaterEqual(scanner._loader_timeout_ms, 60_000)
