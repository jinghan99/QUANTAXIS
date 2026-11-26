"""真实行情加载器测试（使用假集合，不连数据库）。"""
from __future__ import annotations

import unittest
from datetime import datetime

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAFetch.chan.loader import (
    SHANGHAI,
    DataUnavailable,
    DailyBarLoader,
    market_of,
)


class FakeCursor:
    def __init__(self, docs):
        self.docs = docs

    def hint(self, *_a, **_k):
        return self

    def sort(self, key, order=1):
        self.docs = sorted(self.docs, key=lambda d: d[key], reverse=(order < 0))
        return self

    def max_time_ms(self, *_a, **_k):
        return self

    def __iter__(self):
        return iter(self.docs)


class FakeCollection:
    def __init__(self, docs):
        self.docs = docs

    def find(self, flt, proj=None):
        s, e = flt["date"]["$gte"], flt["date"]["$lte"]
        out = [
            d
            for d in self.docs
            if d["market"] == flt["market"]
            and d["code"] == flt["code"]
            and s <= d["date"] <= e
        ]
        return FakeCursor(out)


class FakeMinCollection:
    """``stock_min`` 假集合：``datetime`` 是 ``YYYY-MM-DD HH:MM`` 字符串。"""

    def __init__(self, docs):
        self.docs = docs

    def find(self, flt, proj=None):
        s = flt["datetime"]["$gte"]
        upper = flt["datetime"].get("$lt")
        out = []
        for d in self.docs:
            if d["market"] != flt["market"] or d["code"] != flt["code"]:
                continue
            if d["type"] != flt["type"]:
                continue
            if not s <= d["datetime"]:
                continue
            if upper is not None and not d["datetime"] < upper:
                continue
            if "$lte" in flt["datetime"] and not d["datetime"] <= flt["datetime"]["$lte"]:
                continue
            out.append(d)
        return FakeCursor(out)


class FakeQFQCollection(FakeCollection):
    """``stock_day_qfq`` 假集合：额外按 ``snapshot_id`` 过滤。"""

    def find(self, flt, proj=None):
        s, e = flt["date"]["$gte"], flt["date"]["$lte"]
        out = [
            d
            for d in self.docs
            if d.get("snapshot_id") == flt.get("snapshot_id")
            and d["market"] == flt["market"]
            and d["code"] == flt["code"]
            and s <= d["date"] <= e
        ]
        return FakeCursor(out)


class FakeCanonicalCollection:
    def __init__(self, doc):
        self.doc = doc

    def find_one(self, flt, proj=None):
        if not self.doc:
            return None
        if flt.get("environment") and flt["environment"] != self.doc.get("environment"):
            return None
        if flt.get("security_id") and flt["security_id"] != self.doc.get("security_id"):
            return None
        if flt.get("status") and flt["status"] != self.doc.get("status"):
            return None
        return dict(self.doc)


def qfq_docs():
    return [
        {"snapshot_id": "dev-qfq-canonical", "date": "2024-01-02", "market": "SH",
         "code": "600000", "open": 9.1, "high": 10.1, "low": 8.1, "close": 9.6,
         "vol": 90, "amount": 900},
        {"snapshot_id": "dev-qfq-canonical", "date": "2024-01-03", "market": "SH",
         "code": "600000", "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.6,
         "vol": 100, "amount": 1000},
        {"snapshot_id": "other-snapshot", "date": "2024-01-03", "market": "SH",
         "code": "600000", "open": 1, "high": 1, "low": 1, "close": 1,
         "vol": 1, "amount": 1},
    ]


def canonical_doc(first="2024-01-01", last="2024-01-31", row_count=2):
    return {
        "environment": "dev", "security_id": "SH:600000", "status": "completed",
        "snapshot_id": "dev-qfq-canonical", "first_date": first,
        "last_date": last, "row_count": row_count,
    }


def min_docs():
    def bar(dt, close):
        return {"market": "SH", "code": "601899", "type": "60min", "datetime": dt,
                "open": close, "high": close, "low": close, "close": close,
                "vol": 100, "amount": 1000}

    return [
        bar("2026-11-11 15:00", 27.86),
        bar("2026-11-12 10:30", 27.13),
        bar("2026-11-12 11:30", 27.06),
        bar("2026-11-12 14:00", 26.76),
        bar("2026-11-12 15:00", 26.78),
    ]


def docs():
    return [
        {"date": "2024-01-03", "market": "SH", "code": "600000", "open": 10, "high": 11, "low": 9, "close": 10.5, "vol": 100, "amount": 1000},
        {"date": "2024-01-02", "market": "SH", "code": "600000", "open": 9, "high": 10, "low": 8, "close": 9.5, "vol": 90, "amount": 900},
        {"date": "2024-01-02", "market": "SZ", "code": "000001", "open": 9, "high": 10, "low": 8, "close": 9.5, "vol": 90, "amount": 900},
    ]


class TestLoader(unittest.TestCase):
    def test_market_mapping(self):
        self.assertEqual(market_of("600000"), "SH")
        self.assertEqual(market_of("000001"), "SZ")
        self.assertEqual(market_of("300750"), "SZ")
        self.assertEqual(market_of("830799"), "BJ")

    def test_load_sorted_and_parsed(self):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        bars = loader.load("600000", "2024-01-01", "2024-01-31")
        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[0].dt.strftime("%Y-%m-%d"), "2024-01-02")
        self.assertEqual(bars[-1].dt.strftime("%Y-%m-%d"), "2024-01-03")
        self.assertEqual(bars[0].symbol, "SH600000")
        self.assertEqual([b.idx for b in bars], [0, 1])
        self.assertAlmostEqual(bars[0].close, 9.5)

    def test_market_filter_isolated(self):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        bars = loader.load("000001", "2024-01-01", "2024-01-31")
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].symbol, "SZ000001")

    def test_empty_raises(self):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        with self.assertRaises(DataUnavailable):
            loader.load("600000", "1990-01-01", "1990-12-31")

    def test_load_many_partial(self):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        out = loader.load_many(["600000", "999999"], "2024-01-01", "2024-01-31")
        self.assertIn("600000", out)
        self.assertNotIn("999999", out)

    def test_load_many_all_empty_raises(self):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        with self.assertRaises(DataUnavailable):
            loader.load_many(["999999"], "2024-01-01", "2024-01-31")

    # ------------------------------------------------------------------
    # adjust=qfq：读规范前复权快照，缺失显式失败，不回退 raw
    # ------------------------------------------------------------------
    def _qfq_loader(self, canonical=None):
        return DailyBarLoader(
            collection=FakeCollection(docs()),
            qfq_collection=FakeQFQCollection(qfq_docs()),
            canonical_collection=FakeCanonicalCollection(
                canonical if canonical is not None else canonical_doc()),
        )

    def test_qfq_load_reads_canonical_snapshot_only(self):
        loader = self._qfq_loader()
        bars = loader.load("600000", "2024-01-01", "2024-01-31", adjust="qfq")
        self.assertEqual(len(bars), 2)
        self.assertAlmostEqual(bars[0].close, 9.6)
        self.assertAlmostEqual(bars[-1].close, 10.6)
        self.assertEqual(loader.last_source["adjustment"], "qfq")
        self.assertEqual(loader.last_source["snapshot_id"], "dev-qfq-canonical")
        self.assertEqual(loader.last_source["coverage"], "full")

    def test_qfq_marks_partial_when_snapshot_does_not_cover_window(self):
        loader = self._qfq_loader(canonical_doc(first="2024-01-02", last="2024-01-02"))
        loader.load("600000", "2023-01-01", "2024-01-31", adjust="qfq")
        self.assertEqual(loader.last_source["coverage"], "partial")
        self.assertEqual(loader.last_source["first_date"], "2024-01-02")
        self.assertEqual(loader.last_source["last_date"], "2024-01-02")

    def test_qfq_without_canonical_snapshot_raises(self):
        loader = self._qfq_loader(canonical=None)
        loader.canonical_collection = FakeCanonicalCollection(None)
        with self.assertRaises(DataUnavailable):
            loader.load("600000", "2024-01-01", "2024-01-31", adjust="qfq")

    def test_qfq_minute_freq_is_explicitly_unsupported(self):
        loader = self._qfq_loader()
        with self.assertRaises(DataUnavailable):
            loader.load_freq(
                "600000", "60m", "2024-01-01", "2024-01-31", adjust="qfq"
            )

    def test_bad_adjust_value_raises(self):
        loader = self._qfq_loader()
        with self.assertRaises(ValueError):
            loader.load("600000", "2024-01-01", "2024-01-31", adjust="hfq")

    # ------------------------------------------------------------------
    # stock_min：结束日当天的 bar 必须能读到（datetime 是 "YYYY-MM-DD HH:MM"）
    # ------------------------------------------------------------------
    def _min_loader(self, now=None):
        loader = DailyBarLoader(collection=FakeCollection(docs()))
        loader.min_collection = FakeMinCollection(min_docs())
        return loader

    def test_load_min_includes_end_day_bars(self):
        """回归：end="2026-11-12" 时当天 4 根 60 分钟 bar 不得被丢弃。"""
        loader = self._min_loader()
        bars = loader.load_min(
            "601899", "2026-11-01", "2026-11-12", freq="60min",
            now=datetime(2026, 11, 12, 21, 0, tzinfo=SHANGHAI),
        )
        self.assertEqual(len(bars), 5)
        self.assertEqual(bars[-1].dt.strftime("%Y-%m-%d %H:%M"), "2026-11-12 15:00")
        self.assertEqual(
            [b.dt.strftime("%H:%M") for b in bars[-4:]],
            ["10:30", "11:30", "14:00", "15:00"],
        )

    def test_load_min_excludes_forming_bar(self):
        """现在 11:00 时，10:30 已走完要能读，11:30 未走完不得返回。"""
        loader = self._min_loader()
        bars = loader.load_min(
            "601899", "2026-11-01", "2026-11-12", freq="60min",
            now=datetime(2026, 11, 12, 11, 0, tzinfo=SHANGHAI),
        )
        self.assertEqual(bars[-1].dt.strftime("%H:%M"), "10:30")
        self.assertEqual(len(bars), 2)

    def test_load_min_out_of_window_raises(self):
        loader = self._min_loader()
        with self.assertRaises(DataUnavailable):
            loader.load_min(
                "601899", "2026-12-01", "2026-12-02", freq="60min",
                now=datetime(2026, 12, 2, 21, 0, tzinfo=SHANGHAI),
            )


class DateCursor:
    def __init__(self, dates):
        self.dates = list(dates)

    def sort(self, key, order=1):
        self.dates.sort(reverse=(order < 0))
        return self

    def limit(self, n):
        self.dates = self.dates[:n]
        return self

    def __iter__(self):
        return iter({"date": d} for d in self.dates)


class CountCollection:
    """只有 ``date`` 与行数的假集合，用于完整交易日判定。"""

    def __init__(self, counts):
        self.counts = dict(counts)

    def find(self, flt, proj=None):
        return DateCursor(self.counts.keys())

    def find_one(self, flt, proj=None, sort=None):
        cond = flt.get("date")
        if isinstance(cond, dict) and "$lt" in cond:
            pool = [d for d in self.counts if d < cond["$lt"]]
        else:
            pool = list(self.counts)
        pool.sort(reverse=True)
        return {"date": pool[0]} if pool else None

    def count_documents(self, flt, **_kw):
        return self.counts.get(flt["date"], 0)


class TestCompleteTradeDate(unittest.TestCase):
    """A1：最后完整交易日（当日采集未完成时不得使用）。"""

    def _loader(self, counts):
        return DailyBarLoader(collection=CountCollection(counts))

    def test_skips_partial_latest_day(self):
        loader = self._loader({
            "2026-11-13": 2,
            "2026-11-12": 5573,
            "2026-11-11": 5574,
        })
        self.assertEqual(loader.latest_complete_trade_date(), "2026-11-12")

    def test_single_day_with_many_docs_does_not_collapse_candidates(self):
        """回归：11-13 有 2970 行（53%）时不得因单日文档过多而误判为完整。"""
        loader = self._loader({
            "2026-11-13": 2970,
            "2026-11-12": 5573,
            "2026-11-11": 5574,
        })
        self.assertEqual(loader.latest_complete_trade_date(), "2026-11-12")

    def test_returns_latest_when_complete(self):
        loader = self._loader({
            "2026-11-13": 5573,
            "2026-11-12": 5570,
        })
        self.assertEqual(loader.latest_complete_trade_date(), "2026-11-13")

    def test_all_partial_raises(self):
        loader = self._loader({
            "2026-11-13": 2,
            "2026-11-12": 3,
            "2026-11-11": 4,
        })
        with self.assertRaises(DataUnavailable):
            loader.latest_complete_trade_date(lookback_days=2)

    def test_invalid_coverage_raises(self):
        loader = self._loader({"2026-11-13": 5573})
        with self.assertRaises(ValueError):
            loader.latest_complete_trade_date(min_coverage=0)
        with self.assertRaises(ValueError):
            loader.latest_complete_trade_date(lookback_days=0)

    def test_tolerance_boundary(self):
        """恰好 95% 视为完整，94% 视为不完整（需至少三个交易日才有参照）。"""
        ok = self._loader({"2026-11-13": 95, "2026-11-12": 100, "2026-11-11": 100})
        self.assertEqual(ok.latest_complete_trade_date(), "2026-11-13")
        bad = self._loader({"2026-11-13": 94, "2026-11-12": 100, "2026-11-11": 100})
        self.assertEqual(bad.latest_complete_trade_date(), "2026-11-12")

    def test_two_days_with_partial_newest_raises(self):
        """只有两个交易日且最新日残缺时，宁可显式失败也不猜。"""
        loader = self._loader({"2026-11-13": 2, "2026-11-12": 5000})
        with self.assertRaises(DataUnavailable):
            loader.latest_complete_trade_date()


if __name__ == "__main__":
    unittest.main()
