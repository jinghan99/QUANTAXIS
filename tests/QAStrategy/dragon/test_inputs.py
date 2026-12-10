"""Dragon input-layer tests with a fake Mongo-like database."""
import unittest

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource


def _match(row, query):
    for key, cond in query.items():
        if key == "$and":
            if not all(_match(row, part) for part in cond):
                return False
            continue
        if key == "$or":
            if not any(_match(row, part) for part in cond):
                return False
            continue
        value = row.get(key)
        if isinstance(cond, dict):
            if "$in" in cond and value not in cond["$in"]:
                return False
            if "$gte" in cond and (value is None or value < cond["$gte"]):
                return False
            if "$lte" in cond and (value is None or value > cond["$lte"]):
                return False
            if "$ne" in cond and value == cond["$ne"]:
                return False
        elif value != cond:
            return False
    return True


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction=None):
        if isinstance(key, list):
            for field, order in reversed(key):
                self.rows.sort(key=lambda row: row.get(field) or "", reverse=order < 0)
        else:
            self.rows.sort(key=lambda row: row.get(key) or "", reverse=direction == -1)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def __iter__(self):
        return iter(self.rows)


class FakeCollection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def find(self, query=None, projection=None, **kwargs):
        return FakeCursor([row for row in self.rows if _match(row, query or {})])

    def find_one(self, query=None, projection=None, sort=None, **kwargs):
        rows = [row for row in self.rows if _match(row, query or {})]
        if sort:
            for field, order in reversed(sort):
                rows.sort(key=lambda row: row.get(field), reverse=order < 0)
        return rows[0] if rows else None

    def estimated_document_count(self):
        return len(self.rows)


class FakeDB(dict):
    def __getitem__(self, name):
        if name not in self:
            dict.__setitem__(self, name, FakeCollection())
        return dict.__getitem__(self, name)


def _bar_rows():
    rows = []
    for date in ("2026-01-05", "2026-01-06"):
        for security_id, market, code, close in (
                ("SH:600000", "SH", "600000", 10.0),
                ("SZ:000001", "SZ", "000001", 20.0),
                ("SZ:300750", "SZ", "300750", 30.0)):
            rows.append({"security_id": security_id, "market": market, "code": code,
                         "date": date, "open": close * 0.99, "high": close * 1.02,
                         "low": close * 0.98, "close": close,
                         "vol": 1000, "amount": 100_000_000.0})
    return rows


class InputTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.db["stock_list"] = FakeCollection([
            {"code": "600000", "name": "浦发银行", "sse": "sh"},
            {"code": "000001", "name": "平安银行", "sse": "sz"},
            {"code": "300750", "name": "宁德时代", "sse": "sz"},
            {"code": "830799", "name": "艾融软件", "sse": "bj"},
            {"code": "600001", "name": "*ST某某", "sse": "sh"},
        ])
        self.db["stock_day"] = FakeCollection(_bar_rows())
        self.db["stock_day_qfq"] = FakeCollection(_bar_rows())
        self.db["trading_calendar_days"] = FakeCollection([
            {"environment": "dev", "market": "SH", "date": "2026-01-05"},
            {"environment": "dev", "market": "SH", "date": "2026-01-06"},
        ])
        self.source = DragonInputSource(self.db, environment="dev")

    def test_universe_excludes_bj_and_st(self):
        universe = self.source.universe()
        self.assertEqual({row["security_id"] for row in universe},
                         {"SH:600000", "SZ:000001", "SZ:300750"})
        self.assertTrue(all(row["name"] for row in universe))

    def test_calendar_and_latest_date(self):
        self.assertEqual(self.source.latest_trade_date(), "2026-01-06")
        self.assertEqual(self.source.recent_trade_dates(1), ["2026-01-06"])
        self.assertEqual(self.source.previous_trade_date("2026-01-06"), "2026-01-05")

    def test_cross_section_groups_by_date(self):
        grouped = self.source.load_cross_section(["2026-01-05"])
        self.assertEqual(len(grouped["2026-01-05"]), 3)
        self.assertIn("SH:600000", {row["security_id"] for row in grouped["2026-01-05"]})

    def test_load_bars_parses_and_reports_coverage(self):
        bars, coverage = self.source.load_bars(["SH:600000"], "2026-01-01", "2026-01-10")
        self.assertEqual(len(bars["SH:600000"]), 2)
        self.assertEqual(coverage["with_bars"], 1)
        self.assertEqual(bars["SH:600000"][0].date, "2026-01-05")


if __name__ == "__main__":
    unittest.main()
