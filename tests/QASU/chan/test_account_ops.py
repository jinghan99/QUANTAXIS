"""账户操作点读取测试（内存假库 / 假账户仓储，不连 MongoDB）。"""
from __future__ import annotations

import unittest
from unittest import mock

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QASU.chan import account_ops
from QUANTAXIS.QASU.desk.market_repository import QueryError


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, order=1):
        self.rows.sort(key=lambda r: r.get(key) or "", reverse=(order < 0))
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    def __iter__(self):
        return iter(self.rows)


class FakeOperations:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None, max_time_ms=None):
        kinds = set(query.get("kind", {}).get("$in", [])) if isinstance(
            query.get("kind"), dict) else set()
        out = [
            row for row in self.rows
            if (not kinds or row.get("kind") in kinds)
            and (query.get("security_id") in (None, row.get("security_id")))
            and (query.get("account_cookie") in (None, row.get("account_cookie")))
            and (query.get("model") in (None, row.get("model")))
        ]
        return FakeCursor(out)


class FakeDatabase:
    def __init__(self, rows):
        self.account_operations = FakeOperations(rows)


class FakeRepository:
    accounts = ["real_main"]
    positions = []

    def __init__(self, database, realtime_database):
        pass

    def list(self, model):
        return {"items": [{"account_cookie": cookie} for cookie in self.accounts]}

    def detail(self, model, cookie):
        return {"account": {"trading_day": "2026-11-13"}, "positions": self.positions}


def patch_repository():
    return mock.patch.object(account_ops, "AccountRepository", FakeRepository)


def op(kind, security_id, price, quantity, created_at, account="real_main", model="realtime"):
    return {
        "account_cookie": account, "model": model, "kind": kind,
        "security_id": security_id, "price": price, "quantity": quantity,
        "created_at": created_at,
    }


class TestAccountOverlay(unittest.TestCase):
    def setUp(self):
        FakeRepository.accounts = ["real_main"]
        FakeRepository.positions = []
        self.rows = []

    def _load(self, **kwargs):
        with patch_repository():
            return account_ops.load_account_overlay(
                FakeDatabase(self.rows), object(), **kwargs
            )

    def test_operations_mapped_to_buy_and_sell(self):
        self.rows = [
            op("position_open", "SH:601899", 27.29, 200, "2026-11-12T02:00:00+00:00"),
            op("position_close", "SH:601899", 28.5, 100, "2026-11-14T06:00:00+00:00"),
        ]
        raw = self._load(symbol="SH601899", source="real")
        self.assertEqual(raw["status"], "available")
        self.assertEqual([i["side"] for i in raw["operations"]], ["buy", "sell"])
        self.assertEqual(raw["operations"][0]["date"], "2026-11-12")
        self.assertAlmostEqual(raw["operations"][0]["amount"], 5458.0, places=2)

    def test_utc_evening_counts_as_next_shanghai_day(self):
        self.rows = [op("position_open", "SH:601899", 27.29, 200, "2026-11-12T20:00:00+00:00")]
        raw = self._load(symbol="SH:601899")
        self.assertEqual(raw["operations"][0]["date"], "2026-11-13")

    def test_imported_position_is_partial_with_cost_only(self):
        FakeRepository.positions = [{
            "security_id": "SH:601899", "quantity": 200.0, "average_price": 27.29,
            "last_price": 26.38, "market_value": 5276.0, "name": "紫金矿业",
        }]
        raw = self._load(symbol="SH601899")
        self.assertEqual(raw["status"], "partial")
        self.assertIsNotNone(raw["position"])
        self.assertTrue(any("成本线" in note for note in raw["notes"]))

    def test_empty_account_returns_empty(self):
        raw = self._load(symbol="SH601899")
        self.assertEqual(raw["status"], "empty")
        self.assertTrue(raw["notes"])

    def test_no_accounts_is_empty(self):
        FakeRepository.accounts = []
        raw = self._load(symbol="SH601899")
        self.assertEqual(raw["status"], "empty")
        self.assertIn("账户列表为空", raw["notes"][0])

    def test_unknown_account_rejected(self):
        with self.assertRaises(QueryError):
            self._load(symbol="SH601899", account="nope")

    def test_bad_symbol_rejected(self):
        with self.assertRaises(QueryError):
            self._load(symbol="600000")

    def test_bad_source_rejected(self):
        with self.assertRaises(QueryError):
            self._load(symbol="SH600000", source="paper")

    def test_date_window_filters_operations(self):
        self.rows = [
            op("position_open", "SH:601899", 20.0, 100, "2025-01-06T02:00:00+00:00"),
            op("position_open", "SH:601899", 27.0, 100, "2026-11-12T02:00:00+00:00"),
        ]
        raw = self._load(symbol="SH601899", start="2026-01-01", end="2026-12-31")
        self.assertEqual(len(raw["operations"]), 1)
        self.assertEqual(raw["operations"][0]["date"], "2026-11-12")

    def test_rows_without_price_are_dropped_and_noted(self):
        self.rows = [op("position_open", "SH:601899", None, None, "2026-11-12T02:00:00+00:00")]
        raw = self._load(symbol="SH601899")
        self.assertEqual(raw["status"], "empty")
        self.assertTrue(any("缺少价格" in note for note in raw["notes"]))


if __name__ == "__main__":
    unittest.main()
