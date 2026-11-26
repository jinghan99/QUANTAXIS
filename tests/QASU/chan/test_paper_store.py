"""D4：模拟盘台账落库测试（内存假库，不连共享 MongoDB）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QASU.chan.paper_store import (
    ACCOUNTS_COLLECTION,
    FILLS_COLLECTION,
    ORDERS_COLLECTION,
    PaperLedgerError,
    PaperLedgerStore,
)


class FakeCollection:
    """只实现 store 用到的接口：create_index / update_one / find_one / count_documents。"""

    def __init__(self):
        self.rows = []
        self.indexes = []

    def create_index(self, keys, unique=False, name=None):
        self.indexes.append((tuple(keys), unique, name))
        return name

    def update_one(self, flt, update, upsert=False):
        for row in self.rows:
            if all(row.get(k) == v for k, v in flt.items()):
                row.update(update.get("$set", {}))
                return type("R", (), {"matched_count": 1, "upserted_id": None})()
        doc = {**flt, **update.get("$set", {})}
        self.rows.append(doc)
        return type("R", (), {"matched_count": 0, "upserted_id": "new"})()

    def find_one(self, flt, sort=None):
        matches = []
        for row in self.rows:
            ok = True
            for key, value in flt.items():
                if isinstance(value, dict) and "$lt" in value:
                    ok = ok and str(row.get(key)) < value["$lt"]
                else:
                    ok = ok and row.get(key) == value
            if ok:
                matches.append(row)
        if sort:
            key, order = sort[0]
            matches.sort(key=lambda r: r.get(key) or "", reverse=(order < 0))
        return dict(matches[0]) if matches else None

    def count_documents(self, flt):
        return sum(
            1 for row in self.rows
            if all(row.get(k) == v for k, v in flt.items())
        )


class FakeDatabase:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())


def orders_payload(run_id="PAPER-X", as_of="2026-11-13"):
    return {
        "run_id": run_id,
        "as_of": as_of,
        "generated_at": "2026-11-13T16:40:00+08:00",
        "digest": "abc123",
        "orders": [
            {"symbol": "SH600000", "side": "buy", "reason": "B1", "signal_type": "B1", "uid": "u1"},
        ],
    }


def account_payload(run_id="PAPER-X", as_of="2026-11-13"):
    return {
        **orders_payload(run_id, as_of),
        "account": {"status": "available", "cash": 91234.5, "holdings": 1, "resumed": False},
        "account_state": {
            "cash": 91234.5,
            "holdings": {"SH600000": {"shares": 1000, "cost": 8765.5, "buy_date": "2026-11-13"}},
            "pending_buy": [],
            "pending_sell": [],
        },
    }


class TestPaperLedgerStore(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.store = PaperLedgerStore(self.db, environment="test")

    def test_collections_and_indexes(self):
        self.store.ensure_indexes()
        self.assertIn(ORDERS_COLLECTION, self.db.collections)
        self.assertIn(FILLS_COLLECTION, self.db.collections)
        self.assertIn(ACCOUNTS_COLLECTION, self.db.collections)
        unique = [
            idx for idx in self.db[ORDERS_COLLECTION].indexes if idx[1]
        ]
        self.assertTrue(unique)
        self.assertEqual(unique[0][0], (("environment", 1), ("run_id", 1), ("as_of", 1)))

    def test_save_orders_is_idempotent(self):
        self.store.save_orders(orders_payload())
        self.store.save_orders(orders_payload())
        self.assertEqual(self.store.counts()["orders"], 1)
        doc = self.store.load_orders("2026-11-13")
        self.assertEqual(doc["count"], 1)
        self.assertEqual(doc["environment"], "test")

    def test_save_account_and_latest(self):
        self.store.save_account(account_payload(as_of="2026-11-12"))
        self.store.save_account(account_payload(as_of="2026-11-13"))
        latest = self.store.latest_account(as_of="2026-11-14")
        self.assertEqual(latest["as_of"], "2026-11-13")
        self.assertEqual(latest["holdings_count"], 1)
        self.assertEqual(latest["account_state"]["holdings"]["SH600000"]["shares"], 1000)
        older = self.store.latest_account(as_of="2026-11-13")
        self.assertEqual(older["as_of"], "2026-11-12")
        self.assertIsNone(self.store.latest_account(as_of="2026-11-01"))

    def test_save_fills_records_failures(self):
        self.store.save_fills({
            **orders_payload(),
            "status": "fail", "expected": 2, "executed": 1,
            "missing": [["SH600000", "buy"]], "unexpected": [], "matched": [],
        })
        doc = self.store.fills.find_one({"environment": "test"})
        self.assertEqual(doc["status"], "fail")
        self.assertEqual(doc["missing"], [["SH600000", "buy"]])

    def test_environment_isolation(self):
        self.store.save_orders(orders_payload())
        prod = PaperLedgerStore(self.db, environment="prod")
        prod.ensure_indexes()
        self.assertEqual(prod.counts()["orders"], 0)
        prod.save_orders(orders_payload())
        self.assertEqual(self.store.counts()["orders"], 1)

    def test_invalid_environment_rejected(self):
        with self.assertRaises(PaperLedgerError):
            PaperLedgerStore(self.db, environment="staging")

    def test_invalid_as_of_rejected(self):
        with self.assertRaises(PaperLedgerError):
            self.store.save_orders({**orders_payload(), "as_of": "2026/11/13"})
        with self.assertRaises(PaperLedgerError):
            self.store.save_orders({**orders_payload(), "run_id": ""})


if __name__ == "__main__":
    unittest.main()
