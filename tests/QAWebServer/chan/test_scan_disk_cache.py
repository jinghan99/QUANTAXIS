"""扫描结果落盘缓存测试（临时目录，不连库）。"""
from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan.scan_cache import ScanDiskCache


def payload(marker="a"):
    return {"status": "available", "items": [{"security_id": "SH600000", "marker": marker}]}


class TestScanDiskCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = ScanDiskCache(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip(self):
        key = ("v2.0", "2026-11-19", 5)
        self.assertTrue(self.cache.set(key, "2026-11-19", payload()))
        self.assertEqual(self.cache.get(key, "2026-11-19"), payload())

    def test_different_as_of_misses(self):
        key = ("v2.0", "2026-11-19", 5)
        self.cache.set(key, "2026-11-19", payload())
        self.assertIsNone(self.cache.get(key, "2026-11-20"))

    def test_different_key_misses(self):
        self.cache.set(("k1",), "2026-11-19", payload())
        self.assertIsNone(self.cache.get(("k2",), "2026-11-19"))

    def test_failed_payload_not_stored(self):
        self.assertFalse(self.cache.set(("k",), "2026-11-19", {"status": "failed"}))
        self.assertIsNone(self.cache.get(("k",), "2026-11-19"))

    def test_corrupt_file_is_ignored(self):
        key = ("k",)
        self.cache.set(key, "2026-11-19", payload())
        path = next(pathlib.Path(self.tmp.name).glob("*.json"))
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.cache.get(key, "2026-11-19"))

    def test_atomic_write_leaves_no_tmp(self):
        self.cache.set(("k",), "2026-11-19", payload())
        self.assertEqual(list(pathlib.Path(self.tmp.name).glob("*.tmp")), [])

    def test_clear_and_count(self):
        self.cache.set(("k1",), "2026-11-19", payload())
        self.cache.set(("k2",), "2026-11-19", payload("b"))
        self.assertEqual(self.cache.files_for("2026-11-19"), 2)
        self.assertEqual(self.cache.clear(), 2)
        self.assertEqual(self.cache.files_for("2026-11-19"), 0)


if __name__ == "__main__":
    unittest.main()
