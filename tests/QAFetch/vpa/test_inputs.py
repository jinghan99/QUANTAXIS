"""Calendar and source-reader contracts; all generated rows are test fixtures."""
from datetime import date
from copy import deepcopy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
import vpa.contracts as contracts
from vpa.components import component

calendar = component("QAFetch", "calendar")
inputs = component("QAFetch", "inputs")


def matches(row, query):
    for key, value in query.items():
        actual = row.get(key)
        if isinstance(value, dict):
            for operator, bound in value.items():
                if operator == "$gte" and not actual >= bound: return False
                if operator == "$lte" and not actual <= bound: return False
                if operator == "$in" and actual not in bound: return False
        elif actual != value:
            return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = deepcopy(rows)
        self.position = 0
    def sort(self, key, order=1):
        keys = key if isinstance(key, list) else [(key, order)]
        for field, direction in reversed(keys): self.rows.sort(key=lambda row: row.get(field, ""), reverse=direction < 0)
        return self
    def limit(self, value): self.rows = self.rows[:value]; return self
    def max_time_ms(self, value):
        if value != 15000: raise AssertionError("ordinary timeout changed")
        return self
    def __iter__(self): return self
    def __next__(self):
        if self.position >= len(self.rows):
            raise StopIteration
        row = self.rows[self.position]
        self.position += 1
        return row


class Collection:
    def __init__(self, rows): self.rows, self.queries = rows, []
    def find(self, query, projection=None, **kwargs):
        self.queries.append(deepcopy(query))
        return Cursor([row for row in self.rows if matches(row, query)])
    def find_one(self, query, projection=None, **kwargs):
        return next((deepcopy(row) for row in self.rows if matches(row, query)), None)


class FixtureDB:
    def __init__(self):
        days = calendar.calendar_window("SH", date(2026, 1, 5), date(2026, 10, 30))["sessions"]
        raw, qfq = [], []
        for index, day in enumerate(days):
            close = 20.0 + index * 0.01
            row = dict(date=day.isoformat(), security_id="SH:600000", market="SH", code="600000",
                       date_stamp=1.0, open=close - .1, high=close + .5, low=close - .5, close=close,
                       vol=1000.0, amount=close * 100000, source="contract_fixture",
                       fetched_at="2026-11-01T13:32:00+00:00", task_id="fixture_snapshot",
                       units={"price": "CNY", "vol": "100-share lots", "amount": "CNY"})
            raw.append(row)
            qfq.append(dict(row, snapshot_id="fixture_snapshot", adj=1.0, anchor="2026-10-30",
                            algorithm="fixture_identity", raw_version="fixture_raw", actions_version="fixture_actions"))
        self.stock_day, self.stock_day_qfq = Collection(raw), Collection(qfq)
        self.stock_xdxr, self.vpa_reference_snapshots = Collection([]), Collection([])
        self.stock_list = Collection([])


class CalendarTests(unittest.TestCase):
    def test_official_closures_are_not_trading_sessions(self):
        result = calendar.calendar_window("SH", date(2026, 1, 1), date(2026, 10, 30))
        self.assertEqual(len(result["sessions"]), 198)
        for day in (date(2026, 2, 23), date(2026, 5, 4), date(2026, 5, 5), date(2026, 10, 10)):
            self.assertNotIn(day, result["sessions"])
        self.assertIn(date(2026, 2, 24), result["sessions"])
        self.assertIn(date(2026, 5, 6), result["sessions"])
        self.assertEqual(len(result["data_version"]), 64)
        self.assertEqual(result["available_at"].date(), date(2025, 12, 22))

    def test_missing_year_and_market_are_explicitly_unsupported(self):
        for market, start in (("BJ", date(2026, 1, 1)), ("SH", date(2025, 1, 1))):
            with self.assertRaises(calendar.CalendarUnavailable):
                calendar.calendar_window(market, start, date(2026, 10, 30))


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.db = FixtureDB()
        self.reader = inputs.MongoVPAInputs(self.db, contracts)

    def test_snapshot_query_is_bounded_and_source_units_preserved(self):
        result = self.reader.load("SH:600000", "2026-01-05", "2026-10-30")
        self.assertTrue(result["coverage_verified"])
        self.assertEqual(result["snapshot_id"], "fixture_snapshot")
        self.assertEqual(len(result["stock"].raw_bars), 198)
        self.assertEqual(result["stock"].volume_unit, "100-share lots")
        self.assertTrue(all(query["snapshot_id"] == "fixture_snapshot" for query in self.db.stock_day_qfq.queries))

    def test_prefix_reanchoring_and_availability_are_explicit(self):
        for row in self.db.stock_day_qfq.rows:
            row["adj"] = 0.8
            for key in ("open", "high", "low", "close"): row[key] *= .8
        result = self.reader.load("SH:600000", "2026-01-05", "2026-09-30")
        self.assertEqual(result["stock"].qfq_bars.iloc[-1]["adj"], 1.0)
        self.assertEqual(result["stock"].raw_evidence.available_at.year, 2026)
        self.assertEqual(result["stock"].raw_evidence.available_at.month, 11)
        self.assertIn("prefix_reanchor", result["stock"].adjustment.method)

    def test_calendar_gap_and_invalid_stored_prices_are_not_hidden(self):
        self.db.stock_day.rows.pop(10)
        self.db.stock_day_qfq.rows.pop(10)
        result = self.reader.load("SH:600000", "2026-01-05", "2026-10-30")
        self.assertFalse(result["coverage_verified"])
        self.assertEqual(len(result["missing_raw"]), 1)
        self.db.stock_day_qfq.rows[-1]["close"] = 10000
        with self.assertRaisesRegex(contracts.InputUnavailable, "factor consistency"):
            self.reader.load("SH:600000", "2026-01-05", "2026-10-30")

    def test_empty_snapshot_is_not_raw_fallback(self):
        with self.assertRaises(contracts.InputUnavailable):
            self.reader.load("SH:600000", "2026-01-05", "2026-10-30", "absent_snapshot")


if __name__ == "__main__": unittest.main()
