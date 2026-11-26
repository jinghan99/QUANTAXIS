"""``/chan/score`` 参数解析测试（纯函数）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan.payload import (
    parse_coverage_query,
    parse_score_query,
)


class TestParseScoreQuery(unittest.TestCase):
    def test_defaults(self):
        q = parse_score_query({"symbol": "SH600000"})
        self.assertEqual(q["symbol"], "SH600000")
        self.assertEqual(q["market"], "SH")
        self.assertEqual(q["code"], "600000")
        self.assertEqual(q["basis"], "bi")

    def test_colon_symbol_normalized(self):
        q = parse_score_query({"symbol": "SZ:000001"})
        self.assertEqual(q["symbol"], "SZ000001")

    def test_bad_symbol(self):
        with self.assertRaises(ValueError):
            parse_score_query({"symbol": "600000"})

    def test_bad_basis(self):
        with self.assertRaises(ValueError):
            parse_score_query({"symbol": "SH600000", "basis": "zzz"})

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            parse_score_query({"symbol": "SH600000", "start": "2025/01/01"})
        with self.assertRaises(ValueError):
            parse_score_query({"symbol": "SH600000", "start": "2026-01-01",
                               "history_start": "2026-02-01"})


class TestParseCoverageQuery(unittest.TestCase):
    def test_normalizes(self):
        q = parse_coverage_query({"symbol": "SH:601899"})
        self.assertEqual(q, {"symbol": "SH601899", "market": "SH", "code": "601899"})

    def test_rejects_bare_code(self):
        with self.assertRaises(ValueError):
            parse_coverage_query({"symbol": "601899"})


if __name__ == "__main__":
    unittest.main()
