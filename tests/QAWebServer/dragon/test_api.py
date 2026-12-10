"""Dragon HTTP adapter tests (tornado; no MongoDB required)."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAWebServer.dragon.handlers import dragon_routes


def _bars(count=40):
    start = date(2026, 1, 1)
    return [Bar((start + timedelta(days=index)).isoformat(),
                10 + index * 0.05, 10.2 + index * 0.05, 9.9 + index * 0.05,
                10 + index * 0.05, 1000.0, 100_000_000.0)
            for index in range(count)]


class FakeSource:
    def latest_trade_date(self):
        return "2026-02-09"

    def coverage(self):
        return {"stock_day": 40, "stock_list": 1}

    def load_bars(self, security_ids, start, end, *, adjust="raw"):
        result = {security_id: _bars() for security_id in security_ids}
        return result, {"collection": adjust, "requested": len(result),
                        "with_bars": len(result)}


class FakeRepository:
    def __init__(self):
        self.runs = {}
        self.candidates_by_run = {}
        self.history_calls = []
        self.events_by_run = {}

    def create_run(self, task):
        self.runs[task["run_id"]] = dict(task)
        return dict(task), True

    def update_run(self, run_id, fields):
        self.runs.setdefault(run_id, {"run_id": run_id}).update(fields)

    def get_run(self, run_id):
        return self.runs.get(run_id)

    def list_runs(self, limit=20):
        return list(self.runs.values())[:limit]

    def candidates(self, run_id, limit=500):
        return self.candidates_by_run.get(run_id, [])[:limit]

    def events(self, run_id, limit=500):
        return self.events_by_run.get(run_id, [])[:limit]

    def save_candidates(self, run_id, items, *, as_of=None):
        self.candidates_by_run[run_id] = list(items)
        return len(items)

    def save_events(self, run_id, items, *, as_of=None):
        self.events_by_run[run_id] = list(items)
        return len(items)

    def history(self, limit=30, *, top=10):
        self.history_calls.append((limit, top))
        return [{
            "as_of": "2026-12-10", "run_id": "r1", "status": "completed",
            "candidate_count": 1, "event_count": 0, "filtered_count": 0,
            "board_basis": "funnel_board_memberships", "board_pit": True,
            "created_at": "2026-12-10T10:00:00+00:00",
            "top": [{"security_id": "SH:600000", "rank": 1, "stage": "leader"}],
        }][:limit]


class FakeScanner:
    def scan(self, request, *, run_id=None, progress=None):
        return {"status": "completed", "run_id": run_id}


class DragonApiTests(AsyncHTTPTestCase):
    def setUp(self):
        self.repository = FakeRepository()
        self.source = FakeSource()
        self.executor = ThreadPoolExecutor(max_workers=1)
        super().setUp()

    def tearDown(self):
        self.executor.shutdown(wait=True)
        super().tearDown()

    def get_app(self):
        return Application(dragon_routes(
            object(), self.source, self.repository, DragonParameters(),
            FakeScanner(), self.executor))

    def test_defaults(self):
        response = self.fetch("/dragon/api/defaults")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["strategy_id"], "dragon")
        self.assertIn("unavailable", payload)

    def test_history_returns_daily_entries(self):
        response = self.fetch("/dragon/api/history?limit=5&top=3")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["status"], "available")
        self.assertEqual(payload["items"][0]["as_of"], "2026-12-10")
        self.assertEqual(payload["items"][0]["top"][0]["security_id"], "SH:600000")
        self.assertEqual(self.repository.history_calls[-1], (5, 3))

    def test_history_rejects_oversized_limit(self):
        response = self.fetch("/dragon/api/history?limit=9999")
        self.assertEqual(response.code, 400)
        self.assertIn("limit", json.loads(response.body)["error"])

    def test_history_rejects_non_integer_top(self):
        response = self.fetch("/dragon/api/history?top=abc")
        self.assertEqual(response.code, 400)

    def test_unknown_run_returns_404(self):
        response = self.fetch("/dragon/api/scans/missing")
        self.assertEqual(response.code, 404)

    def test_invalid_scan_body_returns_400(self):
        response = self.fetch("/dragon/api/scans", method="POST",
                              body=json.dumps({"scope": "specified"}))
        self.assertEqual(response.code, 400)

    def test_invalid_as_of_returns_400(self):
        response = self.fetch("/dragon/api/scans", method="POST",
                              body=json.dumps({"scope": "all", "as_of": "2026-13-99"}))
        self.assertEqual(response.code, 400)

    def test_malformed_json_returns_400(self):
        response = self.fetch("/dragon/api/scans", method="POST", body="{")
        self.assertEqual(response.code, 400)

    def test_invalid_security_returns_400(self):
        for path in ("/dragon/api/securities/bad",
                     "/dragon/api/insight?security_id=bad"):
            with self.subTest(path=path):
                response = self.fetch(path)
                self.assertEqual(response.code, 400)
        response = self.fetch("/dragon/api/scans", method="POST",
                              body=json.dumps({"scope": "specified",
                                               "securities": ["bad"]}))
        self.assertEqual(response.code, 400)

    def test_post_scan_returns_run_id(self):
        response = self.fetch("/dragon/api/scans", method="POST",
                              body=json.dumps({"scope": "all", "as_of": "2026-02-09"}))
        self.assertEqual(response.code, 202)
        payload = json.loads(response.body)
        self.assertEqual(payload["status"], "queued")
        self.assertTrue(payload["run_id"])

    def test_insight_has_four_panels(self):
        response = self.fetch("/dragon/api/insight?security_id=SH:600000")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        for key in ("alerts", "events", "backtest", "probability"):
            self.assertIn(key, payload)
        self.assertEqual(set(payload["probability"]["horizons"]),
                         {"1", "3", "5", "10", "20"})

    def test_insight_with_run_uses_dragon_events(self):
        self.repository.runs["r1"] = {"run_id": "r1", "status": "completed"}
        self.repository.events_by_run["r1"] = [
            {"event_id": "e1", "security_id": "SH:600000",
             "event_date": "2026-01-02", "event_type": "leader_first"},
            {"event_id": "e2", "security_id": "SH:600000",
             "event_date": "2026-01-04", "event_type": "top_risk"},
        ]
        response = self.fetch("/dragon/api/insight?security_id=SH:600000&run_id=r1")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["signal_basis"], "dragon_events")
        self.assertEqual(len(payload["backtest"]["trades"]), 1)
        self.assertEqual(payload["backtest"]["trades"][0]["entry_date"], "2026-01-03")
        self.assertEqual(payload["backtest"]["trades"][0]["exit_date"], "2026-01-05")

    def test_candidates_returns_filtered_reasons(self):
        self.repository.runs["r2"] = {
            "run_id": "r2", "status": "completed",
            "filtered": [{"security_id": "SH:600001", "reason": "20日均成交额低于门槛"}],
        }
        response = self.fetch("/dragon/api/scans/r2/candidates")
        self.assertEqual(response.code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["filtered"][0]["security_id"], "SH:600001")


if __name__ == "__main__":
    unittest.main()
