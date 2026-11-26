"""缠论 JSON 端点 payload 测试。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAWebServer.chan.payload import (
    build_chart, build_table, parse_insight_query, parse_query)


def bars(points, per=6):
    out = []
    dt = datetime(2024, 1, 1)
    idx = 0
    prev = points[0]
    for target in points[1:]:
        for k in range(1, per + 1):
            p = prev + (target - prev) * k / per
            o = prev + (target - prev) * (k - 0.5) / per
            out.append(
                RawBar("SH600000", dt, o, max(o, p) + 0.1, min(o, p) - 0.1, p, 1e5, 1e6, "D", idx)
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target
    return out


class TestParse(unittest.TestCase):
    def test_valid(self):
        q = parse_query({
            "symbol": "sh600000", "freq": "D",
            "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(q["symbol"], "SH600000")
        self.assertEqual(q["code"], "600000")
        self.assertEqual(q["basis"], "bi")
        self.assertEqual(q["limit"], 500)

    def test_missing_symbol(self):
        with self.assertRaises(ValueError):
            parse_query({"start": "2024-01-01", "end": "2024-12-31"})

    def test_bad_symbol(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "600000", "start": "2024-01-01", "end": "2024-12-31"})

    def test_bad_freq(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "freq": "7m",
                         "start": "2024-01-01", "end": "2024-12-31"})

    def test_bad_range(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "start": "2024-12-31", "end": "2024-01-01"})

    def test_bad_limit(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "start": "2024-01-01",
                         "end": "2024-12-31", "limit": "99999"})

    def test_bad_order(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31", "order": "up"})

    def test_order_defaults_to_asc(self):
        q = parse_query({"symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31"})
        self.assertEqual(q["order"], "asc")

    def test_bad_basis(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "start": "2024-01-01",
                         "end": "2024-12-31", "basis": "xxx"})

    def test_adjust_defaults_to_qfq_and_accepts_case(self):
        q = parse_query({"symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31"})
        self.assertEqual(q["adjust"], "qfq")
        qfq = parse_query({"symbol": "SH600000", "start": "2024-01-01",
                           "end": "2024-12-31", "adjust": "QFQ"})
        self.assertEqual(qfq["adjust"], "qfq")

    def test_bad_adjust(self):
        with self.assertRaises(ValueError):
            parse_query({"symbol": "SH600000", "start": "2024-01-01",
                         "end": "2024-12-31", "adjust": "hfq"})


class TestInsightParse(unittest.TestCase):
    def test_defaults(self):
        q = parse_insight_query({
            "symbol": "SH600000", "start": "2024-01-01", "end": "2024-12-31",
        })
        self.assertEqual(q["freq"], "D")
        self.assertEqual(q["history_start"], "2020-01-01")
        self.assertEqual(q["stop_mode"], "trailing")
        self.assertAlmostEqual(q["trail_pct"], 0.08)

    def test_rejects_non_daily(self):
        with self.assertRaises(ValueError):
            parse_insight_query({
                "symbol": "SH600000", "freq": "W",
                "start": "2024-01-01", "end": "2024-12-31",
            })

    def test_history_start_after_start(self):
        with self.assertRaises(ValueError):
            parse_insight_query({
                "symbol": "SH600000", "start": "2024-01-01",
                "end": "2024-12-31", "history_start": "2025-01-01",
            })

    def test_bad_trail_and_stop_mode(self):
        with self.assertRaises(ValueError):
            parse_insight_query({
                "symbol": "SH600000", "start": "2024-01-01",
                "end": "2024-12-31", "trail_pct": "0",
            })
        with self.assertRaises(ValueError):
            parse_insight_query({
                "symbol": "SH600000", "start": "2024-01-01",
                "end": "2024-12-31", "stop_mode": "moon",
            })

    def test_accepts_qfq(self):
        q = parse_insight_query({
            "symbol": "SH600000", "start": "2024-01-01",
            "end": "2024-12-31", "adjust": "qfq",
        })
        self.assertEqual(q["adjust"], "qfq")


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.bars = bars([10, 12, 10, 13, 11, 14, 12, 15, 13, 16, 14])
        self.q = parse_query({
            "symbol": "SH600000", "freq": "D",
            "start": "2024-01-01", "end": "2025-12-31",
        })

    def test_chart_keys(self):
        p = build_chart(self.bars, self.q)
        for key in ("meta", "bars", "fx", "bi", "xd", "zs", "trends", "signals", "hist"):
            self.assertIn(key, p)
        self.assertEqual(len(p["bars"]), len(self.bars))
        self.assertEqual(len(p["meta"]["params_hash"]), 16)
        self.assertEqual(p["meta"]["adjustment"], "qfq")
        self.assertEqual(p["meta"]["source"], {})

    def test_chart_meta_carries_qfq_source(self):
        q = parse_query({"symbol": "SH600000", "freq": "D", "adjust": "qfq",
                         "start": "2024-01-01", "end": "2025-12-31"})
        q["source"] = {"adjustment": "qfq", "snapshot_id": "dev-qfq-canonical",
                       "coverage": "full"}
        p = build_chart(self.bars, q)
        self.assertEqual(p["meta"]["adjustment"], "qfq")
        self.assertEqual(p["meta"]["source"]["snapshot_id"], "dev-qfq-canonical")

    def test_table_pagination(self):
        q = dict(self.q, limit=10, offset=5)
        t = build_table(self.bars, q)
        self.assertEqual(len(t["rows"]), 10)
        self.assertEqual(t["meta"]["offset"], 5)
        self.assertEqual(t["meta"]["total"], len(self.bars))
        self.assertEqual(t["rows"][0]["dt"], t["rows"][0]["dt"])

    def test_table_desc_is_latest_first(self):
        q = dict(self.q, limit=5, offset=0, order="desc")
        t = build_table(self.bars, q)
        self.assertEqual(len(t["rows"]), 5)
        asc = build_table(self.bars, dict(self.q, limit=1, offset=0))
        self.assertNotEqual(t["rows"][0]["dt"], asc["rows"][0]["dt"])
        self.assertGreater(t["rows"][0]["dt"], t["rows"][1]["dt"])

    def test_table_desc_tail_offset(self):
        q = dict(self.q, limit=3, offset=2, order="desc")
        t = build_table(self.bars, q)
        self.assertEqual(len(t["rows"]), 3)

    def test_table_tail(self):
        q = dict(self.q, limit=10, offset=len(self.bars) - 3)
        t = build_table(self.bars, q)
        self.assertEqual(len(t["rows"]), 3)

    def test_basis_bi(self):
        p = build_chart(self.bars, dict(self.q, basis="bi"))
        self.assertEqual(p["meta"]["state"], "available")


if __name__ == "__main__":
    unittest.main()
