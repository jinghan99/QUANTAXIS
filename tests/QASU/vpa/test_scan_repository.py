"""Daily VPA scan persistence contracts on an isolated in-memory Mongo."""
import sys
from pathlib import Path
import unittest

import mongomock

mongomock.SERVER_VERSION = "5.0.5"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from run._bootstrap import configure_backend  # noqa: E402

configure_backend("dev")
from QUANTAXIS.QASU.vpa.scan_repository import ScanRepository  # noqa: E402


class ScanRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.repository = ScanRepository(mongomock.MongoClient().quantaxis)
        self.repository.initialize()

    def test_run_lifecycle_and_attention_sorting(self):
        self.repository.start_run("r1", "2026-11-06", 2, workers=2)
        self.repository.update_run("r1", processed=1, succeeded=1)
        self.repository.finish_run("r1", "completed", processed=2, succeeded=2)
        run = self.repository.get_run("r1")
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["processed"], 2)
        self.assertIsNotNone(run["finished_at"])

        self.repository.save_scan({"security_id": "SH:600000", "as_of_date": "2026-11-06",
                                   "status": "completed", "attention_score": 1.0})
        self.repository.save_scan({"security_id": "SH:601899", "as_of_date": "2026-11-06",
                                   "status": "completed", "attention_score": 9.0})
        rows = self.repository.latest_scans(10)
        self.assertEqual([row["security_id"] for row in rows], ["SH:601899", "SH:600000"])
        code_rows = self.repository.latest_scans(10, sort="code")
        self.assertEqual([row["security_id"] for row in code_rows], ["SH:600000", "SH:601899"])

    def test_same_security_and_date_upserts(self):
        key = {"security_id": "SH:600000", "as_of_date": "2026-11-06"}
        self.repository.save_scan(dict(key, status="completed", attention_score=1))
        self.repository.save_scan(dict(key, status="partial", attention_score=2))
        rows = self.repository.latest_scans(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "partial")
        self.assertEqual(rows[0]["attention_score"], 2)

    def test_intraday_scans_use_a_separate_collection_and_bar_time_key(self):
        self.repository.save_scan({"security_id": "SH:600000", "as_of_date": "2026-11-06",
                                   "bar_time": "2026-11-06 15:00", "status": "completed",
                                   "attention_score": 3}, timeframe="60min")
        self.repository.save_scan({"security_id": "SH:600000", "as_of_date": "2026-11-06",
                                   "bar_time": "2026-11-06 14:00", "status": "completed",
                                   "attention_score": 4}, timeframe="60min")
        intraday = self.repository.latest_scans(10, timeframe="60min")
        self.assertEqual(len(intraday), 2)
        self.assertEqual(intraday[0]["bar_time"], "2026-11-06 14:00")
        self.assertEqual(self.repository.latest_scans(10), [])

    def test_invalid_sort_and_limits_are_explicit(self):
        with self.assertRaises(ValueError):
            self.repository.latest_scans(0)
        with self.assertRaises(ValueError):
            self.repository.latest_scans(10, sort="unknown")


if __name__ == "__main__":
    unittest.main()
