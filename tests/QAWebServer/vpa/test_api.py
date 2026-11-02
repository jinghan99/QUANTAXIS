"""Actual HTTP and task lifecycle on explicit fixtures; no market/persistence claim."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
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


class FixtureInputs:
    def __init__(self):
        self.context, self.stock = fixture()
        self.block = False
        self.release = Event()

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
                    unexpected_dates=[], coverage_verified=True, actions=[])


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
        self.service = ResearchService(self.inputs, self.repository, PARAMETERS, owner_host="contract_fixture_host")
        return Application(component("QAWebServer", "handlers").vpa_routes(self.service))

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

    def test_page_assets_and_actual_chart_contract(self):
        page = self.fetch("/strategies/vpa")
        self.assertEqual(page.code, 200)
        self.assertIn("策略推演", page.body.decode())
        self.assertEqual(self.fetch("/strategies/vpa/assets/app.js").code, 200)
        result = self.post("chart", self.payload())
        self.assertEqual(result.code, 200, result.body)
        body = json.loads(result.body)
        self.assertEqual(len(body["bars"]), 140)
        self.assertFalse(body["historical_pit_verified"])
        self.assertEqual(len(body["indicators"]), 140)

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
