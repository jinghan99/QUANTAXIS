"""自选关注持久化测试（内存假集合，不连共享库）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from pymongo import ReturnDocument

from QUANTAXIS.QASU.chan.watchlist import WatchlistError, WatchlistRepository


class FakeCursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def sort(self, key, order=-1):
        self.docs.sort(key=lambda d: d.get(key) or "", reverse=(order < 0))
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    def __iter__(self):
        return iter(self.docs)


class FakeCollection:
    def __init__(self):
        self.rows = {}
        self.indexes = []
        self.last_update = None

    def create_index(self, keys, unique=False, name=None):
        self.indexes.append((tuple(keys), unique, name))
        return name

    def find(self, flt=None, projection=None):
        return FakeCursor([dict(v) for v in self.rows.values()])

    def find_one_and_update(self, flt, update, upsert=False,
                            return_document=ReturnDocument.AFTER, projection=None):
        self.last_update = update
        set_keys = set(update.get("$set", {}))
        insert_keys = set(update.get("$setOnInsert", {}))
        conflict = set_keys & insert_keys
        assert not conflict, f"$set/$setOnInsert 冲突：{conflict}"
        key = flt["security_id"]
        existing = self.rows.get(key)
        if existing is None:
            if not upsert:
                return None
            doc = {}
            doc.update(update.get("$setOnInsert", {}))
            doc.update(update.get("$set", {}))
            doc["security_id"] = key
            self.rows[key] = doc
            return dict(doc)
        existing.update(update.get("$set", {}))
        return dict(existing)

    def delete_one(self, flt):
        removed = self.rows.pop(flt["security_id"], None)

        class Result:
            deleted_count = 1 if removed else 0

        return Result()


class FakeDatabase(dict):
    def __init__(self):
        super().__init__()
        self._cols = {}

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCollection())


class TestWatchlist(unittest.TestCase):
    def _repo(self):
        return WatchlistRepository(FakeDatabase())

    def test_add_creates_unique_index_once(self):
        repo = self._repo()
        repo.add("SH600000", "浦发银行")
        repo.add("SZ000001", "平安银行")
        self.assertEqual(repo.collection.indexes.count(
            ((("security_id", 1),), True, "security_id_1")), 1)

    def test_add_is_idempotent(self):
        repo = self._repo()
        repo.add("SH600000", "浦发银行")
        doc = repo.add("SH600000", "浦发银行", "核心持仓")
        self.assertEqual(len(repo.list()), 1)
        self.assertEqual(doc["note"], "核心持仓")
        self.assertIn("created_at", doc)
        self.assertIn("updated_at", doc)

    def test_update_paths_do_not_conflict(self):
        repo = self._repo()
        repo.add("SH600000", "浦发银行", "核心持仓")
        update = repo.collection.last_update
        self.assertFalse(set(update["$set"]) & set(update["$setOnInsert"]))
        self.assertEqual(update["$set"]["name"], "浦发银行")
        self.assertIn("security_id", update["$setOnInsert"])

    def test_add_without_fields_keeps_existing(self):
        repo = self._repo()
        repo.add("SH600000", "浦发银行", "核心持仓")
        doc = repo.add("SH:600000")
        self.assertEqual(doc["name"], "浦发银行")
        self.assertEqual(doc["note"], "核心持仓")

    def test_normalize_accepts_colon_form(self):
        repo = self._repo()
        doc = repo.add("sh:600000")
        self.assertEqual(doc["security_id"], "SH600000")

    def test_invalid_security_id(self):
        repo = self._repo()
        for bad in ("600000", "HK00700", "", "SH60000"):
            with self.assertRaises(WatchlistError):
                repo.add(bad)

    def test_note_length_limit(self):
        repo = self._repo()
        with self.assertRaises(WatchlistError):
            repo.add("SH600000", note="x" * 121)

    def test_remove(self):
        repo = self._repo()
        repo.add("SH600000")
        self.assertTrue(repo.remove("SH600000"))
        self.assertFalse(repo.remove("SH600000"))
        self.assertEqual(repo.list(), [])

    def test_list_sorted_by_updated_at(self):
        repo = self._repo()
        repo.add("SH600000")
        repo.add("SZ000001")
        rows = repo.list()
        self.assertEqual(len(rows), 2)
        stamps = [r["updated_at"] for r in rows]
        self.assertEqual(stamps, sorted(stamps, reverse=True))
