"""Handler 层测试：状态码、JSON、错误映射（不启动 Tornado、不连库）。"""
from __future__ import annotations

import json
import sys
import types
import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar


def _bars():
    out = []
    dt = datetime(2024, 1, 1)
    for i in range(60):
        p = 10 + (i % 10) * 0.5
        out.append(RawBar("SH600000", dt, p, p + 0.2, p - 0.2, p, 1e5, 1e6, "D", i))
        dt += timedelta(days=1)
    return out


class DataUnavailable(RuntimeError):
    pass


class FakeLoader:
    behavior = "ok"
    last_freq = None
    last_adjust = None

    def load(self, code, start, end, market=None, adjust=None):
        FakeLoader.last_adjust = adjust
        if FakeLoader.behavior == "unavailable":
            raise DataUnavailable("no data")
        if FakeLoader.behavior == "boom":
            raise RuntimeError("db down")
        return _bars()

    def load_freq(self, code, freq, start, end, market=None, adjust=None, now=None):
        """按频率分派；W/M 用真实聚合，60m/不支持频率走显式错误。"""
        FakeLoader.last_freq = freq
        FakeLoader.last_adjust = adjust
        if freq == "D":
            return self.load(code, start, end, market=market, adjust=adjust)
        if freq in ("W", "M"):
            from QUANTAXIS.QAData.chan.resample import resample_monthly, resample_weekly

            daily = self.load(code, start, end, market=market, adjust=adjust)
            return resample_weekly(daily) if freq == "W" else resample_monthly(daily)
        raise DataUnavailable(f"freq={freq} 不支持：stock_min 仅有 ('60min',)")

    def close(self):
        pass


def install_stubs():
    # tornado.web.HTTPError
    tornado = types.ModuleType("tornado")
    web = types.ModuleType("tornado.web")
    web.HTTPError = type("HTTPError", (Exception,), {})
    tornado.web = web
    sys.modules.setdefault("tornado", tornado)
    sys.modules.setdefault("tornado.web", web)

    # 轻量 QABaseHandler（仅本模块导入 chanhandler 时使用，导入后立即还原，
    # 否则会污染后续测试模块的 QUANTAXIS.QAWebServer.basehandles 导入）
    base = types.ModuleType("QUANTAXIS.QAWebServer.basehandles")
    base.QABaseHandler = type("QABaseHandler", (), {})
    sys.modules["QUANTAXIS.QAWebServer.basehandles"] = base

    # 行情加载器 stub
    loader_mod = types.ModuleType("QUANTAXIS.QAFetch.chan.loader")
    loader_mod.DailyBarLoader = FakeLoader
    loader_mod.DataUnavailable = DataUnavailable
    sys.modules["QUANTAXIS.QAFetch.chan.loader"] = loader_mod


_ORIGINAL_BASEHANDLES = sys.modules.get("QUANTAXIS.QAWebServer.basehandles")
install_stubs()

import QUANTAXIS.QAWebServer.chanhandler as chanhandler  # noqa: E402

# chanhandler already captured its base class; drop the base stub so later test
# modules (desk/collection handlers) import the real implementation. The loader
# stub stays because chanhandler imports it lazily at request time and the real
# package pulls optional data dependencies this unit test does not exercise.
if _ORIGINAL_BASEHANDLES is not None:
    sys.modules["QUANTAXIS.QAWebServer.basehandles"] = _ORIGINAL_BASEHANDLES
else:
    sys.modules.pop("QUANTAXIS.QAWebServer.basehandles", None)


class DemoHandler:
    async def get(self):
        chanhandler.ChanDemoHandler.get.__get__(self)()


def call_demo():
    from pathlib import Path
    h = chanhandler.ChanDemoHandler.__new__(chanhandler.ChanDemoHandler)
    h.request = FakeRequest({})
    h.status = None
    h.headers = {}
    h.body = None
    h.set_status = lambda s: setattr(h, "status", s)
    h.set_header = lambda k, v: h.headers.__setitem__(k, v)
    h.write = lambda b: setattr(h, "body", b)
    return h


class FakeRequest:
    def __init__(self, args):
        self.arguments = {k: [str(v).encode()] for k, v in args.items()}


def call(handler_cls, args):
    h = handler_cls.__new__(handler_cls)
    h.request = FakeRequest(args)
    h.status = None
    h.headers = {}
    h.body = None
    h.set_status = lambda s: setattr(h, "status", s)
    h.set_header = lambda k, v: h.headers.__setitem__(k, v)
    h.write = lambda b: setattr(h, "body", b)
    h._handle(chanhandler.build_chart if handler_cls is chanhandler.ChanChartHandler else chanhandler.build_table)
    return h


class TestDemo(unittest.TestCase):
    def test_resolver_finds_default_demo(self):
        html, path = chanhandler.read_demo_html()
        self.assertIn("缠论结构演示", html)
        self.assertTrue(str(path).endswith("chan_demo.html"))

    def test_resolver_missing(self):
        from pathlib import Path
        with self.assertRaises(FileNotFoundError):
            chanhandler.read_demo_html([Path("/nonexistent/chan_demo.html")])

    def test_demo_handler_200(self):
        import asyncio
        h = call_demo()
        asyncio.get_event_loop().run_until_complete(h.get())
        self.assertEqual(h.status, 200)
        self.assertIn("text/html", h.headers["Content-Type"])
        self.assertIn("缠论结构演示", h.body)

    def test_demo_handler_503(self):
        import asyncio
        from pathlib import Path
        from unittest import mock

        with mock.patch.object(
            chanhandler, "_demo_candidates",
            return_value=[Path("/nonexistent/chan_demo.html")],
        ):
            h = call_demo()
            asyncio.get_event_loop().run_until_complete(h.get())
            self.assertEqual(h.status, 503)


class TestHandler(unittest.TestCase):
    def setUp(self):
        FakeLoader.behavior = "ok"

    def test_chart_ok(self):
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "freq": "D",
            "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 200)
        payload = json.loads(h.body)
        self.assertIn("bars", payload)
        self.assertIn("zs", payload)
        self.assertEqual(payload["meta"]["adjustment"], "qfq")
        self.assertEqual(FakeLoader.last_adjust, "qfq")
        self.assertEqual(h.headers["Content-Type"], "application/json; charset=utf-8")

    def test_chart_qfq_is_dispatched_to_loader(self):
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "freq": "D", "adjust": "qfq",
            "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 200)
        payload = json.loads(h.body)
        self.assertEqual(payload["meta"]["adjustment"], "qfq")
        self.assertEqual(FakeLoader.last_adjust, "qfq")

    def test_table_ok(self):
        h = call(chanhandler.ChanTableHandler, {
            "symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31",
            "limit": "10", "offset": "5",
        })
        self.assertEqual(h.status, 200)
        payload = json.loads(h.body)
        self.assertEqual(len(payload["rows"]), 10)
        self.assertEqual(payload["meta"]["offset"], 5)

    def test_bad_params_400(self):
        h = call(chanhandler.ChanChartHandler, {"symbol": "600000"})
        self.assertEqual(h.status, 400)
        self.assertEqual(json.loads(h.body)["status"], "error")

    def test_unavailable_503(self):
        FakeLoader.behavior = "unavailable"
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 503)
        self.assertEqual(json.loads(h.body)["status"], "unavailable")

    def test_failure_503(self):
        FakeLoader.behavior = "boom"
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 503)
        self.assertEqual(json.loads(h.body)["status"], "failed")


if __name__ == "__main__":
    unittest.main()


class TestFreqDispatch(unittest.TestCase):
    def test_weekly_chart(self):
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "freq": "W",
            "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 200)
        body = json.loads(h.body)
        self.assertEqual(body["meta"]["freq"], "W")
        self.assertEqual(FakeLoader.last_freq, "W")

    def test_monthly_table(self):
        h = call(chanhandler.ChanTableHandler, {
            "symbol": "SH600000", "freq": "M",
            "start": "2024-01-01", "end": "2024-12-31", "limit": "5",
        })
        self.assertEqual(h.status, 200)
        self.assertEqual(json.loads(h.body)["meta"]["freq"], "M")

    def test_unsupported_freq_is_unavailable(self):
        FakeLoader.behavior = "ok"
        h = call(chanhandler.ChanChartHandler, {
            "symbol": "SH600000", "freq": "1m",
            "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(h.status, 503)
        self.assertEqual(json.loads(h.body)["status"], "unavailable")
