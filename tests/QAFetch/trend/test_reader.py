"""Reader contract tests with mongomock (no real MongoDB)."""
import unittest

import mongomock

mongomock.SERVER_VERSION = '5.0.5'

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAFetch.trend.reader import (TrendBarReader,
                                             TrendDataUnavailable)


class TrendReaderTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient().quantaxis
        self.as_of = "2026-11-25"
        for index in range(120):
            code = f"{600000 + index:06d}"
            self.db.stock_list.insert_one({
                "market": "SH", "code": code, "security_id": f"SH:{code}",
                "name": f"测试{index}",
            })
            self.db.stock_day_qfq_canonical.insert_one({
                "security_id": f"SH:{code}", "environment": "dev",
                "status": "completed", "last_date": self.as_of,
                "first_date": "2020-01-02", "row_count": 1000,
            })
        for index in range(108):
            code = f"{600000 + index:06d}"
            self.db.stock_day.insert_one({"date": self.as_of, "market": "SH",
                                          "code": code})
        self.db.market_data_tasks.insert_one({
            "created_at": "2026-11-25T08:00:00+00:00", "status": "interrupted",
            "parameters": {"period": "day", "mode": "incremental",
                           "scope": "all",
                           "end_date": self.as_of,
                           "securities": [f"SH:{600000 + i:06d}" for i in range(120)]},
        })
        self.db.market_data_tasks.insert_one({
            "created_at": "2026-11-25T09:00:00+00:00", "status": "completed",
            "parameters": {"period": "day", "mode": "incremental",
                           "end_date": self.as_of,
                           "securities": ["SH:600000", "SH:600001"]},
        })
        for day in ("2026-11-24", "2026-11-25"):
            self.db.trading_calendar_days.insert_one({
                "environment": "dev", "market": "SH", "date": day,
            })
        for code in ("SH:600000", "SH:600001"):
            self.db.stock_day_qfq.insert_one({
                "snapshot_id": "dev-qfq-canonical", "market": "SH",
                "code": code.split(":")[1], "date": self.as_of,
                "close": 10.0, "high": 10.1, "low": 9.9, "vol": 1000.0,
                "amount": 100000000.0,
            })
        self.reader = TrendBarReader(self.db, environment="dev")

    def test_latest_as_of_requires_ninety_percent_coverage(self):
        day, coverage = self.reader.latest_as_of()
        self.assertEqual(day, self.as_of)
        self.assertEqual(coverage, 1.0)
        self.db.stock_day_qfq_canonical.update_one(
            {"security_id": "SH:600000"}, {"$set": {"last_date": "2026-11-24"}})
        day, coverage = self.reader.latest_as_of()
        self.assertEqual(day, self.as_of)
        self.assertGreaterEqual(coverage, 0.99)

    def test_collection_ready_falls_back_to_stock_day_coverage(self):
        result = self.reader.collection_ready(self.as_of)
        self.assertTrue(result["ready"])
        self.assertEqual(result["task_status"], "interrupted")
        self.assertEqual(result["fallback"], "stock_day coverage")

    def test_collection_ready_rejects_small_latest_task(self):
        self.db.stock_day.delete_many({})
        result = self.reader.collection_ready(self.as_of)
        self.assertFalse(result["ready"])
        self.assertIn("覆盖不足", result["reason"])

    def test_load_bars_uses_snapshot_and_market(self):
        bars = self.reader.load_bars(
            [{"market": "SH", "code": "600000"}, {"market": "SH", "code": "600001"}],
            "2026-11-24", self.as_of, workers=1)
        self.assertEqual(len(bars["SH:600000"]), 1)
        self.assertEqual(bars["SH:600000"][0]["close"], 10.0)
        self.assertEqual(bars["SH:600000"][0]["amount"], 100000000.0)

    def test_latest_as_of_raises_when_empty(self):
        self.db.stock_list.delete_many({})
        with self.assertRaises(TrendDataUnavailable):
            self.reader.latest_as_of()


if __name__ == "__main__":
    unittest.main()
