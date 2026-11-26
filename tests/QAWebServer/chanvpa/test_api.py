"""ChanVPA HTTP 适配的契约测试（不连库、不启动 Tornado）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import pathlib
import sys
import types
import unittest

_ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAData", "QUANTAXIS/QAData"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
    ("QUANTAXIS.QAWebServer", "QUANTAXIS/QAWebServer"),
):
    if _name not in sys.modules:
        _module = types.ModuleType(_name)
        _module.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _module

from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams  # noqa: E402
from tornado.testing import AsyncHTTPTestCase  # noqa: E402
from tornado.web import Application  # noqa: E402

from QUANTAXIS.QAWebServer.chanvpa.handlers import (  # noqa: E402
    HORIZONS,
    chanvpa_routes,
    validate_request,
)

PARAMS = ChanVpaParams.load()


class ValidateRequestTests(unittest.TestCase):
    def test_defaults(self):
        security, params, as_of, include = validate_request({"security_id": "SH600000"}, PARAMS)
        self.assertEqual(security, "SH:600000")
        self.assertEqual(params.analysis_window_days, 730)
        self.assertIsNone(as_of)
        self.assertTrue(include)

    def test_explicit_window_and_date(self):
        security, params, as_of, include = validate_request(
            {"security_id": "SZ:000858", "window_days": 1095,
             "as_of": "2026-11-16", "include_insight": False},
            PARAMS, today=__import__("datetime").date(2026, 11, 17),
        )
        self.assertEqual(security, "SZ:000858")
        self.assertEqual(params.analysis_window_days, 1095)
        self.assertEqual(as_of.isoformat(), "2026-11-16")
        self.assertFalse(include)

    def test_rejects_unknown_field(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "scope": "all"}, PARAMS)

    def test_rejects_invalid_identity(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "600000"}, PARAMS)

    def test_rejects_window_below_minimum(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "window_days": 200}, PARAMS)

    def test_rejects_window_above_limit(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "window_days": 3651}, PARAMS)

    def test_rejects_non_integer_window(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "window_days": "730"}, PARAMS)

    def test_rejects_future_as_of(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "as_of": "2026-12-01"},
                             PARAMS, today=__import__("datetime").date(2026, 11, 17))

    def test_rejects_bad_date_format(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "as_of": "2026/11/16"}, PARAMS)

    def test_rejects_non_boolean_insight_flag(self):
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH600000", "include_insight": "yes"}, PARAMS)


class RoutesTests(unittest.TestCase):
    def test_single_bounded_route(self):
        routes = chanvpa_routes(object(), object(), PARAMS, object(), object())
        self.assertEqual(len(routes), 1)
        pattern, handler, kwargs = routes[0]
        self.assertIn("/chanvpa/api/", pattern)
        self.assertIn("defaults", pattern)
        self.assertIn("analyze", pattern)
        self.assertEqual(set(kwargs), {
            "database", "source", "params", "vpa_parameters", "executor", "code_version",
            "ranker",
        })
        self.assertEqual(tuple(HORIZONS), (1, 3, 5, 10, 20))


class _FakeStockDay:
    def find_one(self, *args, **kwargs):
        raise RuntimeError("no database in unit test")


class _FakeDatabase:
    stock_day = _FakeStockDay()


class _FakeRanker:
    def __init__(self):
        self.calls = []

    def request(self, request, *, force=False):
        self.calls.append((request, force))
        return {
            "status": "warming", "as_of": "2026-11-20", "rows": [],
            "phase": "queued", "done": 0, "total": 0, "progress": 0.0,
            "request": {"horizon": request.horizon},
            "notes": ["首次扫描"],
        }


class HttpContractTests(AsyncHTTPTestCase):
    """真实 Tornado 路由 + 校验/错误映射；不连接 MongoDB。"""

    def get_app(self):
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.ranker = _FakeRanker()
        return Application(chanvpa_routes(
            _FakeDatabase(), object(), PARAMS, object(), self.executor,
            ranker=self.ranker))

    def tearDown(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        super().tearDown()

    def test_defaults_returns_window_and_horizons(self):
        response = self.fetch("/chanvpa/api/defaults")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["window_days"], 730)
        self.assertEqual(payload["horizons"], [1, 3, 5, 10, 20])
        self.assertIsNone(payload["latest_complete_date"])

    def test_invalid_identity_is_400(self):
        response = self.fetch(
            "/chanvpa/api/analyze", method="POST",
            body=json.dumps({"security_id": "600000"}))
        self.assertEqual(response.code, 400)
        self.assertEqual(json.loads(response.body)["status"], "failed")

    def test_window_out_of_range_is_400(self):
        response = self.fetch(
            "/chanvpa/api/analyze", method="POST",
            body=json.dumps({"security_id": "SH:600000", "window_days": 200}))
        self.assertEqual(response.code, 400)

    def test_unknown_field_is_400(self):
        response = self.fetch(
            "/chanvpa/api/analyze", method="POST",
            body=json.dumps({"security_id": "SH:600000", "scope": "all"}))
        self.assertEqual(response.code, 400)

    def test_rank_get_returns_warming_and_passes_horizon(self):
        response = self.fetch("/chanvpa/api/rank?horizon=3&window=5")
        self.assertEqual(response.code, 200)
        self.assertEqual(json.loads(response.body)["status"], "warming")
        request, force = self.ranker.calls[-1]
        self.assertEqual((request.horizon, request.window, force), (3, 5, False))

    def test_rank_post_forces_refresh(self):
        response = self.fetch("/chanvpa/api/rank", method="POST",
                              body=json.dumps({"horizon": 10, "limit": 20}))
        self.assertEqual(response.code, 200)
        request, force = self.ranker.calls[-1]
        self.assertEqual((request.horizon, request.limit, force), (10, 20, True))

    def test_rank_invalid_horizon_is_400(self):
        response = self.fetch("/chanvpa/api/rank?horizon=2")
        self.assertEqual(response.code, 400)

    def test_oversized_body_is_400(self):
        response = self.fetch(
            "/chanvpa/api/analyze", method="POST",
            body=json.dumps({"security_id": "SH:600000", "padding": "x" * 5000}))
        self.assertEqual(response.code, 400)


if __name__ == "__main__":
    unittest.main()
