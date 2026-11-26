"""Actual HTTP and task lifecycle on explicit fixtures; no market/persistence claim."""
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
from threading import Event, Lock
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application
from tests.QAData.vpa.test_contract import PARAMETERS, fixture
from vpa.components import component
from vpa.service import ResearchService


class FakeCalendar:
    def __init__(self, sessions):
        self.sessions = tuple(sessions)

    def window(self, market, start, end):
        selected = tuple(day for day in self.sessions if start <= day <= end)
        return {"sessions": selected,
                "sources": [{"year": start.year, "content_hash": "c" * 64}],
                "data_version": "d" * 64,
                "available_at": datetime(2026, 1, 1, tzinfo=timezone.utc)}

    def coverage(self, market):
        return {"status": "available", "market": market,
                "min_date": self.sessions[0].isoformat(),
                "max_date": self.sessions[-1].isoformat(),
                "years": sorted({day.year for day in self.sessions}),
                "trading_days": len(self.sessions)}


class FixtureInputs:
    def __init__(self):
        self.context, self.stock = fixture()
        self.block = False
        self.release = Event()
        self.calendar = FakeCalendar(self.context.trading_dates)

    def defaults(self):
        return dict(security_id=self.stock.security_id, start_date=self.context.trading_dates[0].isoformat(),
                    end_date=self.context.as_of_date.isoformat(), mode="retrospective_reconstruction")

    def securities(self, query="", limit=30):
        return [dict(security_id=self.stock.security_id, name="合约测试证券")]

    def execution_reference(self, security, start, end): return None

    def load(self, security, start, end, snapshot=None):
        if self.block: self.release.wait(3)
        day = date.fromisoformat(end)
        days = tuple(value for value in self.context.trading_dates if value <= day)
        stock = replace(self.stock, raw_bars=self.stock.raw_bars.loc[self.stock.raw_bars.date <= day].copy(),
                        qfq_bars=self.stock.qfq_bars.loc[self.stock.qfq_bars.date <= day].copy(),
                        raw_evidence=replace(self.stock.raw_evidence, observed_through=day),
                        qfq_evidence=replace(self.stock.qfq_evidence, observed_through=day),
                        actions_evidence=replace(self.stock.actions_evidence, observed_through=day),
                        adjustment=replace(self.stock.adjustment, anchor=day))
        return dict(stock=stock, calendar=dict(sessions=days, sources=[], data_version="fixture_calendar",
                    available_at=self.context.calendar_evidence.available_at), snapshot_id="fixture_snapshot",
                    available_at=stock.raw_evidence.available_at, raw_content_hash="fixture_raw_hash",
                    stored_anchor=self.context.as_of_date.isoformat(), missing_raw=[], missing_qfq=[],
                    unexpected_dates=[], coverage_verified=True, actions=[],
                    coverage="full", requested_start=start, requested_end=end,
                    effective_start=start, effective_end=end,
                    snapshot_coverage={"start": start, "end": end})


class FixtureDiscovery:
    def __init__(self):
        self.views = []

    def record_view(self, security_id):
        if security_id != "SH:600000":
            raise ValueError("security_id is not present in the verified stock list.")
        self.views.append(security_id)
        return {"status": "completed", "security_id": security_id,
                "view_date": "2026-11-08", "view_count": len(self.views)}

    def hot_securities(self, limit=10, window_days=90):
        if not 1 <= int(limit) <= 30:
            raise ValueError("limit must be 1..30.")
        if not 7 <= int(window_days) <= 365:
            raise ValueError("window_days must be 7..365.")
        return {"status": "available", "limit": int(limit), "window_days": int(window_days),
                "environment": "dev", "as_of": "2026-11-08",
                "items": [{"security_id": "SH:600000", "name": "合约测试证券",
                           "position_operations": 2, "views": 1,
                           "last_activity_at": "2026-11-08T01:00:00+00:00",
                           "latest_date": "2026-10-30", "latest_close": 10.02,
                           "score": 3.0}],
                "methodology": [], "unavailable": []}


class FakeScanRepository:
    def __init__(self):
        self.runs = {"scan-run-1": {"run_id": "scan-run-1", "status": "completed",
                                    "as_of_date": "2026-10-30", "total": 1}}
        self.scans = [{"security_id": "SZ:000001", "name": "合约测试证券",
                       "as_of_date": "2026-10-30", "status": "completed", "bias": "bullish"}]

    def recent_runs(self, limit=20, timeframe=None):
        if not 1 <= int(limit) <= 100:
            raise ValueError("limit=1..100 required")
        return [row for row in self.runs.values()
                if timeframe is None or row.get("timeframe", "day") == timeframe][:limit]

    def latest_scans(self, limit=100, as_of_date=None, status=None, sort="attention",
                     timeframe="day"):
        if not 1 <= int(limit) <= 500:
            raise ValueError("limit=1..500 required")
        return self.scans[:limit]

    def scans_for(self, security_id, limit=60, timeframe="day"):
        return [row for row in self.scans if row["security_id"] == security_id][:limit]

    def get_run(self, run_id):
        return self.runs.get(run_id)


class FakeScanner:
    def __init__(self):
        self.repository = FakeScanRepository()
        self.calls = []

    def start(self, *, as_of_date=None, securities=None, limit=None, timeframe="day"):
        self.calls.append({"as_of_date": as_of_date, "securities": securities,
                           "limit": limit, "timeframe": timeframe})
        if limit is not None and (not isinstance(limit, int) or limit < 1):
            raise ValueError("limit=1..10000 required")
        return "queued-scan-1"


class FixtureRepository:
    def __init__(self): self.runs = {}; self.lock = Lock()
    def ready(self): return True
    def get(self, run_id):
        with self.lock: return deepcopy(self.runs.get(run_id))
    def recent(self):
        with self.lock: return deepcopy(list(self.runs.values()))
    def admit(self, task):
        with self.lock:
            for row in self.runs.values():
                if row["request_id"] == task["request_id"]:
                    if row["request_hash"] != task["request_hash"]: raise RuntimeError("conflicting request_id")
                    return deepcopy(row), False
                if row["status"] in ("queued", "running", "saving"): raise RuntimeError("active research run")
            self.runs[task["run_id"]] = deepcopy(task)
        return deepcopy(task), True
    def update(self, run_id, terminal=False, **fields):
        with self.lock: self.runs[run_id].update(deepcopy(fields))
    def save_result(self, run_id, result):
        self.update(run_id, terminal=True, status=result["status"], result=deepcopy(result), readback_verified=True)
    def request_cancel(self, run_id):
        with self.lock:
            if run_id in self.runs: self.runs[run_id]["cancel_requested"] = True
        return self.get(run_id)
    def rows(self, run_id, kind, offset=0, limit=100):
        if not 0 <= offset <= 100000 or not 1 <= limit <= 500: raise ValueError("invalid pagination")
        return self.get(run_id).get("result", {}).get(kind, [])[offset:offset+limit]
    def save_reference(self, payload): return dict(status="completed", readback_verified=True, content_hash="fixture")


class APITests(AsyncHTTPTestCase):
    def get_app(self):
        self.inputs, self.repository = FixtureInputs(), FixtureRepository()
        self.discovery = FixtureDiscovery()
        self.scanner = FakeScanner()
        self.service = ResearchService(self.inputs, self.repository, PARAMETERS, owner_host="contract_fixture_host")
        return Application(component("QAWebServer", "handlers").vpa_routes(
            self.service, self.discovery, self.scanner))

    def tearDown(self):
        self.inputs.release.set()
        self.service.close()
        super().tearDown()

    def payload(self, **updates):
        return dict(self.inputs.defaults(), **updates)

    def post(self, action, payload):
        return self.fetch("/vpa/api/" + action, method="POST", body=json.dumps(payload),
                          headers={"Content-Type": "application/json"})

    def wait_run(self, run_id):
        for _ in range(100):
            response = self.fetch("/vpa/api/runs/" + run_id)
            result = json.loads(response.body)
            if result["status"] not in ("queued", "running", "saving"): return result
            time.sleep(.02)
        self.fail("fixture task failed to reach a terminal state")

    def test_page_removed_and_actual_chart_contract(self):
        self.assertEqual(self.fetch("/strategies/vpa").code, 404)
        self.assertEqual(self.fetch("/strategies/vpa/assets/app.js").code, 404)
        result = self.post("chart", self.payload())
        self.assertEqual(result.code, 200, result.body)
        body = json.loads(result.body)
        self.assertEqual(len(body["bars"]), 140)
        self.assertFalse(body["historical_pit_verified"])
        self.assertEqual(len(body["indicators"]), 140)
        outlook = body["analysis"]["outlook"]
        self.assertIn("horizon_forecasts", outlook)
        self.assertEqual(set(outlook["horizon_forecasts"]), {"5", "10", "20"})
        self.assertEqual(outlook["probability"]["model"], "base_rate")
        self.assertEqual(outlook["probability"]["predictive_status"], "no_validated_edge_base_rate")
        self.assertIn("items", outlook["alerts"])
        self.assertIn("summary", outlook["alerts"])

    def test_chart_bars_can_be_deferred_and_analysis_is_cached(self):
        bars = self.post("chart", self.payload(include_analysis=False))
        self.assertEqual(bars.code, 200, bars.body)
        bars_body = json.loads(bars.body)
        self.assertEqual(len(bars_body["bars"]), 140)
        self.assertIsNone(bars_body["analysis"])
        self.assertEqual(bars_body["analysis_status"], "deferred")

        first = self.post("analysis", self.payload())
        self.assertEqual(first.code, 200, first.body)
        first_body = json.loads(first.body)
        self.assertFalse(first_body["cached"])
        self.assertEqual(first_body["analysis_status"], "ready")
        self.assertIn("horizon_forecasts", first_body["analysis"]["outlook"])

        second = self.post("analysis", self.payload())
        self.assertEqual(second.code, 200, second.body)
        second_body = json.loads(second.body)
        self.assertTrue(second_body["cached"])
        self.assertEqual(second_body["analysis"]["events"], first_body["analysis"]["events"])

        invalid = self.post("chart", self.payload(include_analysis="no"))
        self.assertEqual(invalid.code, 400)

    def test_analysis_cache_key_tracks_snapshot_and_content(self):
        request = {"security_id": "SH:600000", "mode": "retrospective_reconstruction",
                   "timeframe": "day"}
        base = {"snapshot_id": "s1", "effective_start": "2026-01-01",
                "effective_end": "2026-11-08", "raw_content_hash": "raw-a",
                "stock": type("Stock", (), {"qfq_evidence": type("Evidence", (), {"version": "qfq-a"})()})()}
        changed = dict(base, raw_content_hash="raw-b")
        self.assertNotEqual(self.service._analysis_cache_key(request, base),
                            self.service._analysis_cache_key(request, changed))

    def test_preflight_missing_execution_and_strict_pit(self):
        result = self.post("preflight", self.payload())
        self.assertEqual(result.code, 200)
        body = json.loads(result.body)
        self.assertTrue(body["analysis_ready"])
        self.assertFalse(body["backtest_ready"])
        strict = self.post("preflight", self.payload(mode="pit"))
        self.assertEqual(strict.code, 200)
        # Same-day fixture capture precedes the explicit 15:10 decision.
        self.assertTrue(json.loads(strict.body)["historical_pit_verified"])

    def test_bad_json_unknown_fields_and_missing_run_are_errors(self):
        response = self.fetch("/vpa/api/chart", method="POST", body="{", headers={"Content-Type": "application/json"})
        self.assertEqual(response.code, 400)
        self.assertEqual(self.post("chart", self.payload(extra="invalid")).code, 400)
        self.assertEqual(self.fetch("/vpa/api/runs/absent").code, 404)
        self.assertEqual(self.post("references", {}).code, 400)

    def test_persisted_task_idempotency_and_result_pagination(self):
        payload = self.payload(kind="analyze", request_id="fixture_request")
        first = self.post("runs", payload)
        self.assertEqual(first.code, 202, first.body)
        run_id = json.loads(first.body)["run_id"]
        result = self.wait_run(run_id)
        self.assertIn(result["status"], ("completed", "partial"))
        self.assertTrue(result["readback_verified"])
        repeated = self.post("runs", payload)
        self.assertEqual(json.loads(repeated.body)["run_id"], run_id)
        self.assertEqual(len(self.repository.runs), 1)
        self.assertEqual(self.fetch(f"/vpa/api/runs/{run_id}/events?limit=501").code, 400)
        self.assertEqual(self.fetch(f"/vpa/api/runs/{run_id}/export").code, 200)

    def test_hot_securities_and_view_receipts(self):
        hot = self.fetch("/vpa/api/hot?limit=5&window_days=30")
        self.assertEqual(hot.code, 200, hot.body)
        body = json.loads(hot.body)
        self.assertEqual(body["status"], "available")
        self.assertEqual(body["items"][0]["security_id"], "SH:600000")
        self.assertEqual(self.fetch("/vpa/api/hot?limit=31").code, 400)
        self.assertEqual(self.fetch("/vpa/api/hot?window_days=6").code, 400)

        first = self.post("views", {"security_id": "SH:600000"})
        self.assertEqual(first.code, 200, first.body)
        self.assertEqual(json.loads(first.body)["view_count"], 1)
        self.assertEqual(self.post("views", {"security_id": "SZ:300390"}).code, 400)
        self.assertEqual(self.post("views", {"security_id": "600000"}).code, 400)

    def test_daily_scan_endpoints(self):
        runs = self.fetch("/vpa/api/scans?limit=5")
        self.assertEqual(runs.code, 200, runs.body)
        self.assertEqual(json.loads(runs.body)["items"][0]["run_id"], "scan-run-1")
        latest = self.fetch("/vpa/api/scans/latest?limit=5&status=completed")
        self.assertEqual(latest.code, 200, latest.body)
        self.assertEqual(json.loads(latest.body)["items"][0]["security_id"], "SZ:000001")
        history = self.fetch("/vpa/api/scans?security=SZ:000001")
        self.assertEqual(history.code, 200, history.body)
        self.assertEqual(len(json.loads(history.body)["items"]), 1)
        queued = self.post("scans", {"limit": 3})
        self.assertEqual(queued.code, 202, queued.body)
        self.assertEqual(json.loads(queued.body)["run_id"], "queued-scan-1")
        self.assertEqual(self.scanner.calls[0]["limit"], 3)
        self.assertEqual(self.post("scans", {"unknown": 1}).code, 400)
        self.assertEqual(self.fetch("/vpa/api/scans/absent").code, 404)

    def test_cancel_is_a_request_until_worker_receipt(self):
        self.inputs.block = True
        response = self.post("runs", self.payload(kind="replay", request_id="fixture_cancel"))
        run_id = json.loads(response.body)["run_id"]
        cancelled = self.post(f"runs/{run_id}/cancel", {})
        self.assertEqual(cancelled.code, 200)
        self.assertTrue(json.loads(cancelled.body)["cancel_requested"])
        self.inputs.release.set()
        self.assertEqual(self.wait_run(run_id)["status"], "cancelled")


if __name__ == "__main__": unittest.main()
