"""频率分派与成交额排行测试（假集合，不连数据库）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAFetch.chan.loader import DataUnavailable, DailyBarLoader


class Cursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def hint(self, *_a, **_k):
        return self

    def sort(self, key, order=1):
        self.docs.sort(key=lambda d: d[key], reverse=(order < 0))
        return self

    def max_time_ms(self, *_a, **_k):
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    def __iter__(self):
        return iter(self.docs)


def _match(doc, flt):
    for key, cond in flt.items():
        if key in ("market", "code", "date", "type", "datetime"):
            value = doc.get(key)
            if isinstance(cond, dict):
                if "$in" in cond and value not in cond["$in"]:
                    return False
                if "$gte" in cond and not (str(value) >= str(cond["$gte"])):
                    return False
                if "$lte" in cond and not (str(value) <= str(cond["$lte"])):
                    return False
                if "$lt" in cond and not (str(value) < str(cond["$lt"])):
                    return False
            elif value != cond:
                return False
        else:
            return False
    return True


class Collection:
    def __init__(self, docs, database=None, name="stock_day"):
        self.docs = docs
        self.database = database
        self.name = name

    def find(self, flt, proj=None):
        return Cursor([d for d in self.docs if _match(d, flt)])

    def find_one(self, flt, proj=None, sort=None):
        rows = [d for d in self.docs if _match(d, flt)]
        if sort:
            key, order = sort[0]
            rows.sort(key=lambda d: d[key], reverse=(order < 0))
        return rows[0] if rows else None

    def count_documents(self, flt, **_kw):
        return sum(1 for d in self.docs if _match(d, flt))


class Database(dict):
    def __getitem__(self, name):
        return dict.__getitem__(self, name)


def day_docs(n=40, code="600000", market="SH", amount=1e8):
    base = datetime(2024, 1, 1)
    return [
        {
            "date": (base + timedelta(days=i)).strftime("%Y-%m-%d"),
            "market": market,
            "code": code,
            "open": 10.0,
            "high": 10.2,
            "low": 9.8,
            "close": 10.0 + i * 0.01,
            "vol": 1e5,
            "amount": amount,
        }
        for i in range(n)
    ]


class TestLoadFreq(unittest.TestCase):
    def _loader(self):
        daily = Collection(day_docs())
        min_col = Collection(
            [
                {
                    "datetime": f"2026-09-0{i + 1} 15:00",
                    "market": "SH",
                    "code": "600000",
                    "type": "60min",
                    "open": 10.0,
                    "high": 10.5,
                    "low": 9.5,
                    "close": 10.2,
                    "vol": 1e4,
                    "amount": 1e6,
                }
                for i in range(5)
            ]
        )
        loader = DailyBarLoader(collection=daily)
        loader.min_collection = min_col
        return loader

    def test_daily(self):
        bars = self._loader().load_freq("600000", "D", "2024-01-01", "2024-12-31", market="SH")
        self.assertEqual(len(bars), 40)
        self.assertEqual(bars[0].freq, "D")

    def test_weekly_and_monthly_resample(self):
        loader = self._loader()
        weekly = loader.load_freq("600000", "W", "2024-01-01", "2024-12-31", market="SH")
        monthly = loader.load_freq("600000", "M", "2024-01-01", "2024-12-31", market="SH")
        self.assertTrue(weekly and weekly[0].freq == "W")
        self.assertTrue(monthly and monthly[0].freq == "M")
        self.assertLess(len(weekly), 40)
        self.assertLessEqual(len(monthly), len(weekly))

    def test_60m_uses_min_collection(self):
        bars = self._loader().load_freq("600000", "60m", "2026-09-01", "2026-09-30", market="SH")
        self.assertEqual(len(bars), 5)
        self.assertEqual(bars[0].freq, "60min")
        self.assertEqual(bars[0].dt.hour, 15)

    def test_missing_min_freq_is_explicit(self):
        with self.assertRaises(DataUnavailable) as ctx:
            self._loader().load_freq("600000", "15m", "2026-09-01", "2026-09-30", market="SH")
        self.assertIn("stock_min.type=15min", str(ctx.exception))

    def test_unknown_freq_is_explicit(self):
        with self.assertRaises(DataUnavailable):
            self._loader().load_freq("600000", "S", "2026-09-01", "2026-09-30", market="SH")


class TestTurnoverRanking(unittest.TestCase):
    def _loader(self):
        db = Database(
            {
                "stock_list": Collection(
                    [
                        {"code": "600000", "name": "浦发银行"},
                        {"code": "000001", "name": "平安银行"},
                        {"code": "600002", "name": "ST样本"},
                    ],
                    name="stock_list",
                )
            }
        )
        docs = []
        docs += day_docs(30, code="600000", market="SH", amount=5e8)
        docs += day_docs(30, code="000001", market="SZ", amount=1e8)
        docs += day_docs(30, code="600002", market="SH", amount=9e8)
        daily = Collection(docs, database=db)
        loader = DailyBarLoader(collection=daily)
        return loader

    def test_ranking_excludes_st_and_sorts(self):
        rows = self._loader().top_by_turnover(days=20, limit=10)
        ids = [r["security_id"] for r in rows]
        self.assertEqual(ids, ["SH600000", "SZ000001"])
        self.assertEqual(rows[0]["name"], "浦发银行")
        self.assertEqual(rows[0]["last_date"], "2024-01-30")
        self.assertGreater(rows[0]["avg_amount"], rows[1]["avg_amount"])

    def test_limit_is_respected(self):
        rows = self._loader().top_by_turnover(days=20, limit=1)
        self.assertEqual(len(rows), 1)

    def test_missing_history_is_filtered(self):
        loader = self._loader()
        loader.collection.docs = [d for d in loader.collection.docs if d["code"] != "000001"]
        rows = loader.top_by_turnover(days=20, limit=10)
        self.assertNotIn("SZ000001", [r["security_id"] for r in rows])
