"""Calendar and source-reader contracts; all generated rows are test fixtures."""
from datetime import date, datetime
from copy import deepcopy
import sys
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
import vpa.contracts as contracts
from vpa.components import base_component, component

calendar = base_component("QAFetch", "trading_calendar")
calendar_refresh = base_component("QAFetch", "trading_calendar_refresh")
inputs = component("QAFetch", "inputs")


def matches(row, query):
    for key, value in query.items():
        if key == "$or":
            if not any(matches(row, clause) for clause in value):
                return False
            continue
        actual = row.get(key)
        if isinstance(value, dict):
            for operator, bound in value.items():
                if operator == "$gte" and not actual >= bound: return False
                if operator == "$lte" and not actual <= bound: return False
                if operator == "$in" and actual not in bound: return False
        elif isinstance(actual, list) and not isinstance(value, list):
            if value not in actual:
                return False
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


def calendar_fixture():
    """In-memory equivalent of the Mongo calendar collections."""
    days, snapshots = [], []
    for year, metadata in calendar_refresh.OFFICIAL_SNAPSHOTS.items():
        sessions = calendar_refresh.expected_sessions(year, metadata["intervals"])
        publication = date.fromisoformat(metadata["publication_date"])
        available = datetime.combine(publication, datetime.min.time(), ZoneInfo("Asia/Shanghai")).replace(
            hour=23, minute=59, second=59)
        market_dates = {"SH": sessions, "SZ": sessions,
                        "BJ": [value for value in sessions if value >= "2021-11-15"]}
        for market, values in market_dates.items():
            days.extend({"environment": "dev", "market": market, "date": value,
                         "year": year, "is_trading_day": True} for value in values)
        snapshots.append({
            "environment": "dev", "year": year, "markets": ["SH", "SZ", "BJ"],
            "min_date": sessions[0], "max_date": sessions[-1], "count": len(sessions),
            "market_ranges": {market: {"min_date": values[0], "max_date": values[-1],
                                       "count": len(values)}
                              for market, values in market_dates.items() if values},
            "available_at": available.isoformat(), "content_hash": f"fixture-{year}",
        })
    return days, snapshots


class FixtureDB:
    def __init__(self):
        calendar_days, calendar_snapshots = calendar_fixture()
        self.trading_calendar_days = Collection(calendar_days)
        self.trading_calendar_snapshots = Collection(calendar_snapshots)
        days = [date.fromisoformat(row["date"]) for row in calendar_days
                if row["market"] == "SH" and "2026-01-05" <= row["date"] <= "2026-10-30"]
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
        self.stock_day_qfq_canonical = Collection([])
        self.stock_xdxr, self.vpa_reference_snapshots = Collection([]), Collection([])
        self.stock_list = Collection([])
        self.market_data_tasks = Collection([{
            "_id": "fixture_snapshot",
            "parameters": {"start_date": "2026-01-05", "end_date": "2026-10-30"},
            "created_at": "2026-11-01T13:32:00+00:00",
        }])

    def __getitem__(self, name):
        return getattr(self, name)


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.db = FixtureDB()
        self.calendar = calendar.MongoTradingCalendar(self.db)

    def test_official_closures_are_not_trading_sessions(self):
        result = calendar.calendar_window("SH", date(2026, 1, 1), date(2026, 10, 30), self.calendar)
        self.assertEqual(len(result["sessions"]), 198)
        for day in (date(2026, 2, 23), date(2026, 5, 4), date(2026, 5, 5), date(2026, 10, 10)):
            self.assertNotIn(day, result["sessions"])
        self.assertIn(date(2026, 2, 24), result["sessions"])
        self.assertIn(date(2026, 5, 6), result["sessions"])
        self.assertEqual(len(result["data_version"]), 64)
        self.assertEqual(result["available_at"].date(), date(2025, 12, 22))

    def test_long_history_snapshots_match_official_closures(self):
        expected_counts = {2020: 243, 2021: 243, 2022: 242, 2023: 242, 2024: 242, 2025: 243, 2026: 242}
        for year, count in expected_counts.items():
            result = calendar.calendar_window("SH", date(year, 1, 1), date(year, 12, 31), self.calendar)
            self.assertEqual(len(result["sessions"]), count, year)
            self.assertEqual(len(result["data_version"]), 64)
        spring_2020 = calendar.calendar_window("SH", date(2020, 1, 20), date(2020, 2, 5),
                                               self.calendar)["sessions"]
        self.assertIn(date(2020, 1, 23), spring_2020)
        self.assertNotIn(date(2020, 1, 24), spring_2020)
        self.assertNotIn(date(2020, 2, 2), spring_2020)
        self.assertIn(date(2020, 2, 3), spring_2020)
        spring_2025 = calendar.calendar_window("SH", date(2025, 1, 24), date(2025, 2, 6),
                                               self.calendar)["sessions"]
        self.assertIn(date(2025, 1, 27), spring_2025)
        self.assertNotIn(date(2025, 1, 28), spring_2025)
        self.assertIn(date(2025, 2, 5), spring_2025)
        combined = calendar.calendar_window("SH", date(2020, 1, 1), date(2026, 12, 31), self.calendar)
        self.assertEqual(len(combined["sources"]), 7)
        self.assertEqual(len(combined["data_version"]), 64)

    def test_bj_calendar_starts_at_exchange_launch(self):
        result = calendar.calendar_window("BJ", date(2025, 11, 6), date(2026, 11, 6), self.calendar)
        self.assertGreater(len(result["sessions"]), 200)
        self.assertTrue(self.calendar.is_trading_day("BJ", "2025-11-06"))
        self.assertIn(date(2021, 11, 15),
                      calendar.calendar_window("BJ", date(2021, 11, 15), date(2021, 11, 30),
                                               self.calendar)["sessions"])
        self.assertIsNone(self.calendar.is_trading_day("BJ", "2021-11-12"))
        with self.assertRaises(calendar.CalendarUnavailable):
            calendar.calendar_window("BJ", date(2020, 1, 1), date(2021, 11, 30), self.calendar)

    def test_missing_year_and_market_are_explicitly_unsupported(self):
        for market, start in (("HK", date(2026, 1, 1)), ("SH", date(2019, 1, 1))):
            with self.assertRaises(calendar.CalendarUnavailable):
                calendar.calendar_window(market, start, date(2026, 10, 30), self.calendar)


class CalendarRefreshTests(unittest.TestCase):
    def test_refresh_validates_official_intervals_before_writing(self):
        intervals = calendar_refresh.OFFICIAL_SNAPSHOTS[2024]["intervals"]
        expected = calendar_refresh.expected_sessions(2024, intervals)
        snapshot = calendar_refresh.build_snapshot(
            2024, expected, source_kind="fixture", retrieved_at=datetime(2026, 11, 5, tzinfo=ZoneInfo("Asia/Shanghai")))
        self.assertTrue(snapshot["validation"]["matched"])
        self.assertEqual(snapshot["validation"]["expected_sessions"], 242)
        self.assertEqual(snapshot["year"], 2024)

    def test_refresh_rejects_a_mismatched_source(self):
        intervals = calendar_refresh.OFFICIAL_SNAPSHOTS[2024]["intervals"]
        expected = calendar_refresh.expected_sessions(2024, intervals)
        with self.assertRaises(ValueError):
            calendar_refresh.build_snapshot(
                2024, expected[:-1], source_kind="fixture",
                retrieved_at=datetime(2026, 11, 5, tzinfo=ZoneInfo("Asia/Shanghai")))


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.db = FixtureDB()
        self.reader = inputs.MongoVPAInputs(self.db, contracts, calendar=calendar.MongoTradingCalendar(self.db))

    def test_snapshot_query_is_bounded_and_source_units_preserved(self):
        result = self.reader.load("SH:600000", "2026-01-05", "2026-10-30")
        self.assertTrue(result["coverage_verified"])
        self.assertEqual(result["snapshot_id"], "fixture_snapshot")
        self.assertEqual(len(result["stock"].raw_bars), 198)
        self.assertEqual(result["stock"].volume_unit, "100-share lots")
        self.assertTrue(all(query["snapshot_id"] == "fixture_snapshot" for query in self.db.stock_day_qfq.queries))

    def test_canonical_snapshot_is_preferred_and_reported(self):
        self.db.stock_day_qfq_canonical.rows.append({
            "environment": "dev", "security_id": "SH:600000", "status": "completed",
            "snapshot_id": "fixture_snapshot", "first_date": "2026-01-05",
            "last_date": "2026-10-30"})
        result = self.reader.load("SH:600000", "2026-01-05", "2026-10-30")
        self.assertEqual(result["snapshot_kind"], "canonical")
        self.assertEqual(result["snapshot_id"], "fixture_snapshot")

    def test_short_snapshot_touching_end_does_not_replace_full_history(self):
        short_days = {row["date"] for row in self.db.stock_day_qfq.rows if row["date"] >= "2026-09-01"}
        short_rows = [dict(row, snapshot_id="short_snapshot")
                      for row in self.db.stock_day_qfq.rows if row["date"] in short_days]
        self.db.stock_day_qfq.rows.extend(short_rows)
        self.db.market_data_tasks.rows.append({
            "_id": "short_snapshot",
            "parameters": {"start_date": "2026-09-01", "end_date": "2026-11-05"},
            "created_at": "2026-11-06T00:00:00+00:00",
        })
        result = self.reader.load("SH:600000", "2026-01-05", "2026-11-05")
        self.assertEqual(result["snapshot_id"], "fixture_snapshot")
        self.assertEqual(result["effective_end"], "2026-10-30")
        self.assertEqual(len(result["stock"].raw_bars), 198)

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
