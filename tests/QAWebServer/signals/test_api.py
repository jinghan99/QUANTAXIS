"""信号消息 HTTP 契约：路由、查询参数、错误映射（假仓库，不连库）。"""
from __future__ import annotations

import json
import unittest
from typing import Any

from . import _bootstrap  # noqa: F401
from pymongo.errors import ServerSelectionTimeoutError
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

from QUANTAXIS.QAStrategy.signals.contracts import SignalSettingsError
from QUANTAXIS.QAStrategy.signals.service import SignalUnavailable
from QUANTAXIS.QAWebServer.signals.handlers import signal_routes


class FakeRepository:
    environment = "dev"

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail_with: Exception | None = None

    def list_messages(self, **kwargs):
        self.calls.append(("list_messages", kwargs))
        if self.fail_with:
            raise self.fail_with
        return {"items": [{"message_id": "dev|chan|SH:600018|S2|2026-11-11"}],
                "total": 1, "unread": 1, "total_all": 1, "limit": kwargs["limit"],
                "offset": kwargs["offset"], "channel": kwargs["channel"],
                "scope": kwargs["scope"], "severity_min": kwargs["severity_min"],
                "unread_only": kwargs["unread"]}

    def summary(self, **kwargs):
        self.calls.append(("summary", kwargs))
        return {"total": 1, "unread": 1, "by_channel": {"chan": 1}, "by_scope": {"position": 1}}

    def latest_delivery(self):
        return {"delivery_id": "dev-manual-1", "status": "partial", "sources": []}

    def settings(self):
        return {"channels": {"chan": {"enabled": True,
                                      "types": {"S2": True, "B1": True},
                                      "params": {}}},
                "scopes": {"position": True, "watchlist": True, "other": False},
                "severity_min": "info",
                "updated_at": "2026-11-14T10:00:00+00:00"}

    def catalog(self):
        return {"channels": {"chan": {"label": "缠论信号"}}, "scopes": [], "severities": []}

    def save_settings(self, payload):
        self.calls.append(("save_settings", payload))
        if "severity_min" in payload and payload["severity_min"] == "fatal":
            raise SignalSettingsError("severity_min 可选：('info', 'warning', 'critical')")
        return {"channels": {}, "scopes": {"position": True}, "severity_min": "warning"}

    def mark_read(self, ids):
        self.calls.append(("mark_read", ids))
        return len(ids)

    def mark_all_read(self):
        self.calls.append(("mark_all_read",))
        return 3


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail_with: Exception | None = None

    def deliver(self, **kwargs):
        self.calls.append(("deliver", kwargs))
        if self.fail_with:
            raise self.fail_with
        return {
            "delivery_id": "dev-manual-x", "environment": "dev", "trigger": "manual",
            "status": "completed", "as_of": "2026-11-13", "scopes": ["position"],
            "counts": {"collected": 1, "delivered": 1, "filtered": 0, "inserted": 1,
                       "updated": 0},
            "sources": [], "notes": [], "started_at": "", "finished_at": "",
            "duration_ms": 5, "dry_run": kwargs.get("dry_run", False),
        }


class SignalApiTests(AsyncHTTPTestCase):
    def setUp(self):
        self.repository = FakeRepository()
        self.service = FakeService()
        super().setUp()

    def get_app(self) -> Application:
        return Application(signal_routes(self.service, self.repository))

    def json(self, response) -> Any:
        return json.loads(response.body.decode("utf-8"))

    def test_messages_endpoint_forwards_filters_and_returns_summary(self):
        response = self.fetch(
            "/signals/messages?limit=5&offset=2&channel=chan&scope=position"
            "&severity_min=warning&unread=1")
        self.assertEqual(response.code, 200)
        body = self.json(response)
        self.assertEqual(body["status"], "available")
        self.assertEqual(body["environment"], "dev")
        self.assertEqual(body["items"][0]["message_id"], "dev|chan|SH:600018|S2|2026-11-11")
        self.assertEqual(body["summary"]["unread"], 1)
        self.assertEqual(body["latest_delivery"]["delivery_id"], "dev-manual-1")
        _, kwargs = self.repository.calls[0]
        self.assertEqual(body["display_filter"]["severity_min"], "warning")
        self.assertEqual(body["display_filter"]["types"], 2)
        self.assertEqual(body["display_filter"]["scopes"], ["position", "watchlist"])
        self.assertEqual(kwargs["limit"], 5)
        self.assertEqual(kwargs["offset"], 2)
        self.assertEqual(kwargs["channel"], "chan")
        self.assertEqual(kwargs["scope"], "position")
        self.assertEqual(kwargs["severity_min"], "warning")
        self.assertTrue(kwargs["unread"])
        self.assertEqual(sorted(kwargs["types"]), [("chan", "B1"), ("chan", "S2")])
        self.assertEqual(kwargs["scopes"], ["position", "watchlist"])

    def test_bad_pagination_is_a_client_error(self):
        response = self.fetch("/signals/messages?limit=abc")
        self.assertEqual(response.code, 400)
        self.assertIn("limit/offset", self.json(response)["error"])

    def test_repository_error_maps_to_unavailable(self):
        self.repository.fail_with = ServerSelectionTimeoutError("mongo down")
        response = self.fetch("/signals/messages")
        self.assertEqual(response.code, 503)
        self.assertEqual(self.json(response)["status"], "unavailable")

    def test_settings_get_and_post(self):
        response = self.fetch("/signals/settings")
        self.assertEqual(response.code, 200)
        body = self.json(response)
        self.assertEqual(body["options"]["channels"]["chan"]["label"], "缠论信号")
        self.assertEqual(body["scope_counts"]["position"], 0)

        saved = self.fetch("/signals/settings", method="POST",
                           body=json.dumps({"severity_min": "warning"}))
        self.assertEqual(saved.code, 200)
        self.assertEqual(self.json(saved)["status"], "saved")
        self.assertEqual(self.json(saved)["settings"]["severity_min"], "warning")

    def test_settings_validation_error_maps_to_400(self):
        response = self.fetch("/signals/settings", method="POST",
                              body=json.dumps({"severity_min": "fatal"}))
        self.assertEqual(response.code, 400)
        self.assertIn("severity_min 可选", self.json(response)["error"])

    def test_refresh_rejects_unknown_fields_and_runs_delivery(self):
        bad = self.fetch("/signals/refresh", method="POST",
                         body=json.dumps({"scope": "position"}))
        self.assertEqual(bad.code, 400)
        self.assertIn("未知字段", self.json(bad)["error"])

        good = self.fetch("/signals/refresh", method="POST",
                          body=json.dumps({"trigger": "manual", "dry_run": True,
                                           "scopes": ["position"]}))
        self.assertEqual(good.code, 200)
        body = self.json(good)
        self.assertTrue(body["dry_run"])
        self.assertEqual(self.service.calls[0][1]["scopes"], ["position"])
        self.assertTrue(self.service.calls[0][1]["dry_run"])

    def test_refresh_maps_unavailable_data_to_503(self):
        self.service.fail_with = SignalUnavailable("stock_day 没有可用交易日")
        response = self.fetch("/signals/refresh", method="POST", body="{}")
        self.assertEqual(response.code, 503)
        self.assertEqual(self.json(response)["status"], "unavailable")

    def test_mark_read_supports_ids_and_all(self):
        by_id = self.fetch("/signals/read", method="POST",
                           body=json.dumps({"message_ids": ["a", "b"]}))
        self.assertEqual(by_id.code, 200)
        self.assertEqual(self.json(by_id)["updated"], 2)

        all_read = self.fetch("/signals/read", method="POST",
                              body=json.dumps({"all": True}))
        self.assertEqual(all_read.code, 200)
        self.assertEqual(self.json(all_read)["updated"], 3)

    def test_mark_read_requires_ids_or_all(self):
        response = self.fetch("/signals/read", method="POST", body="{}")
        self.assertEqual(response.code, 400)
        self.assertIn("message_ids", self.json(response)["error"])


if __name__ == "__main__":
    unittest.main()
