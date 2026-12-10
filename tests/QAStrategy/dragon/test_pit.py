"""PIT / snapshot board-membership behaviour for the dragon input layer."""
import unittest

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction=None):
        if isinstance(key, list):
            for field, order in reversed(key):
                self.rows.sort(key=lambda row: row.get(field), reverse=order < 0)
        else:
            self.rows.sort(key=lambda row: row.get(key), reverse=direction == -1)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def __iter__(self):
        return iter(self.rows)


def _match(row, query):
    for field, expected in query.items():
        value = row.get(field)
        if isinstance(expected, dict):
            if "$lte" in expected and not (value is not None and value <= expected["$lte"]):
                return False
            if "$ne" in expected and value == expected["$ne"]:
                return False
        elif value != expected:
            return False
    return True


class FakeCollection:
    def __init__(self, rows):
        self.rows = list(rows)

    def find(self, query, projection=None, **kwargs):
        return FakeCursor([row for row in self.rows if _match(row, query)])

    def find_one(self, query, projection=None, **kwargs):
        return next((row for row in self.rows if _match(row, query)), None)

    def estimated_document_count(self):
        return len(self.rows)


class FakeDB(dict):
    def __getitem__(self, name):
        return self.setdefault(name, FakeCollection([]))


class PitBoardTests(unittest.TestCase):
    def test_prefers_pit_membership(self):
        db = FakeDB()
        db["funnel_board_definitions"] = FakeCollection([
            {"board_id": "b1", "board_name": "概念一", "board_type": "concept"},
            {"board_id": "b2", "board_name": "行业一", "board_type": "industry"},
        ])
        db["funnel_board_memberships"] = FakeCollection([
            {"board_id": "b1", "as_of_date": "2026-01-05", "active": True,
             "security_id": "SH:600000", "exchange": "SH", "code": "600000"},
            {"board_id": "b2", "as_of_date": "2026-01-05", "active": True,
             "security_id": "SZ:000001", "exchange": "SZ", "code": "000001"},
            {"board_id": "b1", "as_of_date": "2025-12-01", "active": True,
             "security_id": "SH:600001", "exchange": "SH", "code": "600001"},
        ])
        source = DragonInputSource(db, environment="dev")
        result = source.load_boards("2026-01-10")
        self.assertEqual(result.status, "available")
        self.assertTrue(result.pit)
        self.assertEqual(result.basis, "funnel_board_memberships")
        self.assertEqual(result.as_of, "2026-01-05")
        self.assertEqual(result.boards["b1"]["members"], {"SH:600000"})

    def test_falls_back_to_snapshot_with_explicit_flag(self):
        db = FakeDB()
        db["stock_block"] = FakeCollection([
            {"code": "600000", "blockname": "测试概念", "type": "gn"},
            {"code": "000001", "blockname": "测试行业", "type": "yb"},
            {"code": "600001", "blockname": "指数成分", "type": "zs"},
        ])
        source = DragonInputSource(db, environment="dev")
        result = source.load_boards("2026-01-10")
        self.assertEqual(result.status, "degraded")
        self.assertFalse(result.pit)
        self.assertEqual(result.basis, "stock_block")
        self.assertIsNone(result.as_of)
        self.assertEqual(len(result.boards), 2)
        self.assertTrue(any("不是历史 PIT" in note for note in result.notes))

    def test_unavailable_when_both_sources_empty(self):
        source = DragonInputSource(FakeDB(), environment="dev")
        result = source.load_boards("2026-01-10")
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.pit)

    def test_stale_membership_is_degraded(self):
        db = FakeDB()
        db["funnel_board_definitions"] = FakeCollection([
            {"board_id": "b1", "board_name": "旧题材", "board_type": "concept"},
        ])
        db["funnel_board_memberships"] = FakeCollection([
            {"board_id": "b1", "as_of_date": "2025-01-01", "active": True,
             "security_id": "SH:600000", "exchange": "SH", "code": "600000"},
        ])
        source = DragonInputSource(db, environment="dev")
        result = source.load_boards("2026-01-10", max_age_days=7)
        self.assertEqual(result.status, "degraded")
        self.assertTrue(result.stale)
        self.assertEqual(result.age_days, 374)
        self.assertTrue(any("超过" in note for note in result.notes))


if __name__ == "__main__":
    unittest.main()
