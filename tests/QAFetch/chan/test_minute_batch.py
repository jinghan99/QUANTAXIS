"""``load_min_batch`` 分块失败保留部分结果的回归测试（不连 MongoDB）。"""
from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader


class FakeCursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def hint(self, *_args):
        return self

    def sort(self, *_args, **_kwargs):
        return self

    def max_time_ms(self, *_args):
        return self

    def __iter__(self):
        return iter(self.docs)


class FakeMinCollection:
    """按代码返回文档；可指定某些代码的整批查询直接抛异常。"""

    def __init__(self, fail_full_chunk=False, fail_all=False):
        self.fail_full_chunk = fail_full_chunk
        self.fail_all = fail_all

    def find(self, query, projection=None):
        codes = query["code"].get("$in") if isinstance(query["code"], dict) else [query["code"]]
        if self.fail_all:
            raise RuntimeError("mongo timeout")
        if self.fail_full_chunk and len(codes) > 1:
            raise RuntimeError("mongo timeout (chunk)")
        docs = []
        for code in codes:
            for i in range(5):
                docs.append({
                    "code": code,
                    "datetime": f"2026-11-{10 + i:02d} 15:00",
                    "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0 + i,
                    "vol": 1000.0, "amount": 1e7,
                })
        return FakeCursor(docs)


def make_loader(collection):
    loader = DailyBarLoader.__new__(DailyBarLoader)
    loader.min_collection = collection
    loader.timeout_ms = 100
    loader.last_minute_failures = []
    return loader


class TestLoadMinBatch(unittest.TestCase):
    def test_partial_failure_keeps_other_codes(self):
        loader = make_loader(FakeMinCollection(fail_full_chunk=True))
        out = loader.load_min_batch([("SH", "600000"), ("SH", "600001")], "2026-11-01", "2026-11-20", chunk=2)
        self.assertEqual(sorted(out), ["SH600000", "SH600001"])
        self.assertTrue(loader.last_minute_failures)

    def test_all_fail_returns_empty_without_raising(self):
        loader = make_loader(FakeMinCollection(fail_all=True))
        out = loader.load_min_batch([("SH", "600000"), ("SZ", "000001")], "2026-11-01", "2026-11-20", chunk=2)
        self.assertEqual(out, {})
        self.assertTrue(loader.last_minute_failures)

    def test_success_has_no_failures(self):
        loader = make_loader(FakeMinCollection())
        out = loader.load_min_batch([("SH", "600000")], "2026-11-01", "2026-11-20", chunk=2)
        self.assertEqual(list(out), ["SH600000"])
        self.assertEqual(loader.last_minute_failures, [])
        self.assertEqual(len(out["SH600000"]), 5)
        self.assertEqual(out["SH600000"][0].freq, "60min")


if __name__ == "__main__":
    unittest.main()
