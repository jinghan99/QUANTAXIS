"""Canonical QFQ maintenance contracts on an isolated in-memory Mongo."""
from datetime import datetime, timezone
import sys
from pathlib import Path
import unittest

import mongomock
import pandas as pd

mongomock.SERVER_VERSION = "5.0.5"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from run._bootstrap import configure_backend  # noqa: E402

configure_backend("dev")
from QUANTAXIS.QASU.qfq_canonical import CanonicalQFQRepository  # noqa: E402


def bar(day, close):
    return {"market": "SH", "code": "600000", "security_id": "SH:600000",
            "date": day, "open": close - 0.1, "high": close + 0.2,
            "low": close - 0.2, "close": close, "vol": 1000.0,
            "amount": close * 100000, "source": "fixture", "date_stamp": 1.0,
            "fetched_at": "2026-11-01T00:00:00+00:00",
            "units": {"price": "CNY", "vol": "100-share lots", "amount": "CNY"}}


class CanonicalTests(unittest.TestCase):
    def setUp(self):
        self.database = mongomock.MongoClient().quantaxis
        days = [day.date().isoformat() for day in pd.bdate_range(end="2026-10-30", periods=140)]
        self.database.stock_day.insert_many(
            [bar(day, 10 + index * 0.05) for index, day in enumerate(days)])
        self.days = days
        self.repository = CanonicalQFQRepository(self.database, maximum_bars=2000)
        self.repository.initialize()

    def test_builds_continuous_snapshot_and_skips_unchanged(self):
        receipt = self.repository.sync("SH:600000", run_id="run-1")
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["row_count"], 140)
        self.assertEqual(receipt["first_date"], self.days[0])
        self.assertEqual(receipt["last_date"], self.days[-1])
        rows = list(self.database.stock_day_qfq.find(
            {"snapshot_id": "dev-qfq-canonical", "market": "SH", "code": "600000"},
            {"_id": 0}).sort("date", 1))
        self.assertEqual(len(rows), 140)
        self.assertEqual(len({row["anchor"] for row in rows}), 1)
        self.assertEqual(len({row["raw_version"] for row in rows}), 1)
        self.assertAlmostEqual(rows[-1]["adj"], 1.0, places=12)
        meta = self.repository.get("SH:600000")
        self.assertEqual(meta["status"], "completed")
        self.assertEqual(meta["last_date"], self.days[-1])
        again = self.repository.sync("SH:600000", run_id="run-2")
        self.assertEqual(again["status"], "skipped")

    def test_new_bar_extends_the_same_snapshot(self):
        self.repository.sync("SH:600000")
        new_day = "2026-11-02"
        self.database.stock_day.insert_one(bar(new_day, 12.5))
        receipt = self.repository.sync("SH:600000")
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["mode"], "append")
        self.assertEqual(receipt["last_date"], new_day)
        self.assertEqual(receipt["row_count"], 141)
        rows = list(self.database.stock_day_qfq.find(
            {"snapshot_id": "dev-qfq-canonical"}, {"_id": 0, "date": 1, "adj": 1}).sort("date", 1))
        self.assertEqual(len(rows), 141)
        self.assertAlmostEqual(rows[-1]["adj"], 1.0, places=12)
        forced = self.repository.sync("SH:600000", force_rebuild=True)
        self.assertEqual(forced["mode"], "rebuild")
        self.assertEqual(forced["row_count"], 141)

    def test_new_action_triggers_a_full_rebuild(self):
        self.repository.sync("SH:600000")
        self.database.stock_xdxr.insert_one({
            "security_id": "SH:600000", "date": self.days[20], "category": 1,
            "fenhong": 0.5, "peigu": 0, "peigujia": 0, "songzhuangu": 0})
        receipt = self.repository.sync("SH:600000")
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["mode"], "rebuild")
        first = self.database.stock_day_qfq.find_one(
            {"snapshot_id": "dev-qfq-canonical", "date": self.days[0]})
        self.assertLess(first["adj"], 1.0)

    def test_stale_dates_are_removed(self):
        self.repository.sync("SH:600000")
        self.database.stock_day.delete_one({"date": self.days[3]})
        receipt = self.repository.sync("SH:600000")
        self.assertEqual(receipt["row_count"], 139)
        self.assertIsNone(self.database.stock_day_qfq.find_one(
            {"snapshot_id": "dev-qfq-canonical", "date": self.days[3]}))

    def test_empty_raw_is_an_explicit_error(self):
        with self.assertRaises(ValueError):
            self.repository.sync("SZ:000001")


class BoundedHistoryTests(unittest.TestCase):
    def test_limited_history_skips_without_rebuilding_on_every_run(self):
        database = mongomock.MongoClient().quantaxis
        days = [day.date().isoformat() for day in pd.bdate_range(end="2026-10-30", periods=30)]
        database.stock_day.insert_many(
            [bar(day, 10 + index * 0.05) for index, day in enumerate(days)])
        repository = CanonicalQFQRepository(database, maximum_bars=20)
        repository.initialize()
        first = repository.sync("SH:600000")
        self.assertEqual(first["row_count"], 20)
        self.assertEqual(first["first_date"], days[10])
        second = repository.sync("SH:600000")
        self.assertEqual(second["status"], "skipped")
        self.assertEqual(second["row_count"], 20)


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


class CanonicalInputIntegrationTests(unittest.TestCase):
    def test_appended_canonical_series_is_accepted_by_vpa_inputs(self):
        from datetime import date, datetime, timezone
        from QUANTAXIS.QAFetch.vpa.inputs import MongoVPAInputs
        from QUANTAXIS.QAStrategy.vpa import contracts
        database = mongomock.MongoClient().quantaxis
        days = [date.fromisoformat(day.date().isoformat())
                for day in pd.bdate_range(end="2026-10-30", periods=140)]
        database.stock_day.insert_many(
            [bar(day.isoformat(), 10 + index * 0.05) for index, day in enumerate(days)])
        database.stock_list.insert_one({"market": "SH", "code": "600000",
                                        "security_id": "SH:600000", "name": "浦发银行"})
        repository = CanonicalQFQRepository(database, maximum_bars=2000)
        repository.initialize()
        self.assertEqual(repository.sync("SH:600000")["status"], "completed")
        new_day = "2026-11-02"
        database.stock_day.insert_one(bar(new_day, 12.5))
        appended = repository.sync("SH:600000")
        self.assertEqual(appended["mode"], "append")
        inputs = MongoVPAInputs(database, contracts,
                                calendar=FakeCalendar(days + [date.fromisoformat(new_day)]))
        loaded = inputs.load("SH:600000", days[0].isoformat(), new_day)
        self.assertEqual(loaded["snapshot_kind"], "canonical")
        self.assertEqual(loaded["snapshot_id"], "dev-qfq-canonical")
        self.assertEqual(loaded["effective_end"], new_day)
        self.assertEqual(len(loaded["stock"].qfq_bars), 141)
        self.assertEqual(str(loaded["stock"].qfq_bars.iloc[-1]["date"]), new_day)
        self.assertTrue(loaded["coverage_verified"])
        self.assertTrue(loaded["stock"].volume_comparable)


if __name__ == "__main__":
    unittest.main()
