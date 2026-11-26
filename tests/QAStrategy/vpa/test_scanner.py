"""Daily VPA scanner contracts; fixture bars, no market writes."""
import sys
from datetime import datetime
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

import mongomock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "QUANTAXIS/QAStrategy"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.QAData.vpa.test_contract import PARAMETERS, fixture
from vpa.scanner import DailyVpaScanner


class FakeInputs:
    def __init__(self, database):
        self.db = database
        self.context, self.stock = fixture()

    def load(self, security, start, end):
        return {
            "stock": self.stock,
            "calendar": {"sessions": self.context.trading_dates,
                         "data_version": "fixture_calendar",
                         "available_at": self.context.calendar_evidence.available_at},
            "effective_start": start, "effective_end": end,
            "coverage": "full", "snapshot_id": "fixture_snapshot",
            "snapshot_kind": "canonical", "security_name": "合约测试证券",
            "latest_raw": {"date": end, "close": 10.0, "previous_close": 9.9, "change_pct": 0.01},
        }


class FakeRepository:
    def __init__(self):
        self.runs, self.scans = {}, []

    def start_run(self, run_id, as_of_date, total, timeframe="day", **fields):
        self.runs[run_id] = dict(run_id=run_id, as_of_date=as_of_date, total=total,
                                 timeframe=timeframe, status="running", **fields)

    def update_run(self, run_id, **fields):
        self.runs[run_id].update(fields)

    def finish_run(self, run_id, status, **fields):
        self.runs[run_id].update(status=status, **fields)

    def save_scan(self, document, timeframe="day"):
        self.scans.append(dict(document, timeframe=timeframe))
        return {"status": document.get("status"), "security_id": document["security_id"],
                "timeframe": timeframe}

    def recent_runs(self, limit=20, timeframe=None):
        rows = [run for run in self.runs.values()
                if timeframe is None or run.get("timeframe", "day") == timeframe]
        return list(reversed(rows))[:limit]

    def active_run(self, max_age_hours=6, timeframe=None):
        return next((run for run in self.runs.values()
                     if run.get("status") == "running"
                     and (timeframe is None or run.get("timeframe", "day") == timeframe)), None)

    def latest_scans(self, limit=100, as_of_date=None, status=None, sort="attention",
                     timeframe="day"):
        return [doc for doc in self.scans if doc.get("timeframe", "day") == timeframe][:limit]

    def scans_for(self, security_id, limit=60, timeframe="day"):
        return [doc for doc in self.scans if doc["security_id"] == security_id][:limit]


def database():
    db = mongomock.MongoClient().quantaxis
    db.stock_day.insert_one({"market": "SZ", "code": "000001",
                             "security_id": "SZ:000001", "date": "2026-10-30"})
    return db


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.inputs = FakeInputs(database())
        self.repository = FakeRepository()
        self.scanner = DailyVpaScanner(
            self.inputs, self.repository, PARAMETERS, code_version="fixture_code",
            owner_host="fixture_host", workers=1, lookback_days=420)

    def test_scan_persists_summary_for_explicit_securities(self):
        result = self.scanner.run(securities=["SZ:000001"], limit=1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(self.repository.scans), 1)
        scan = self.repository.scans[0]
        self.assertEqual(scan["security_id"], "SZ:000001")
        self.assertIn(scan["status"], ("completed", "partial"))
        self.assertEqual(scan["snapshot_kind"], "canonical")
        self.assertIn("bias", scan)
        self.assertGreater(scan["bar_count"], 120)
        self.assertFalse(scan["production_eligible"])

    def test_run_if_due_skips_until_daily_collection_is_terminal(self):
        self.inputs.db.market_data_tasks.insert_one({
            "status": "running", "parameters": {"period": "day", "mode": "incremental",
                                                "end_date": "2026-10-30",
                                                "securities": ["SZ:000001"] * 1200}})
        receipt = self.scanner.run_if_due()
        self.assertEqual(receipt["status"], "skipped")
        self.assertEqual(receipt["task_status"], "running")

    def test_run_if_due_skips_a_finished_scan(self):
        self.repository.runs["done"] = {"run_id": "done", "as_of_date": "2026-10-30",
                                        "status": "completed"}
        receipt = self.scanner.run_if_due()
        self.assertEqual(receipt["status"], "skipped")
        self.assertEqual(receipt["run_id"], "done")


if __name__ == "__main__":
    unittest.main()
