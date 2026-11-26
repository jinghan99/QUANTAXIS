"""``/chan/account-ops`` 参数解析与响应映射测试（纯函数）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan.payload import (
    build_account_overlay,
    parse_account_ops_query,
)


class TestParseAccountOpsQuery(unittest.TestCase):
    def test_defaults(self):
        q = parse_account_ops_query({"symbol": "SH600000"})
        self.assertEqual(q["source"], "real")
        self.assertIsNone(q["account"])
        self.assertIsNone(q["start"])

    def test_backtest_source(self):
        q = parse_account_ops_query({"symbol": "SH:600000", "source": "backtest"})
        self.assertEqual(q["source"], "backtest")

    def test_bad_source(self):
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": "SH600000", "source": "paper"})

    def test_bad_symbol(self):
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": ""})
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": "600000"})

    def test_bad_account(self):
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": "SH600000", "account": "a b"})

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": "SH600000", "start": "2026/01/01"})
        with self.assertRaises(ValueError):
            parse_account_ops_query({"symbol": "SH600000", "start": "2026-02-01", "end": "2026-01-01"})


class TestBuildAccountOverlay(unittest.TestCase):
    def raw(self, **kwargs):
        base = {
            "status": "available", "source": "real", "model": "realtime",
            "account": "real_main", "accounts": ["real_main"],
            "security_id": "SH:601899", "trading_day": "2026-11-13",
            "position": None, "operations": [], "notes": [],
        }
        base.update(kwargs)
        return base

    def test_maps_items_and_holding(self):
        raw = self.raw(
            operations=[{"date": "2026-11-12", "side": "buy", "price": 27.29,
                         "quantity": 200.0, "amount": 5458.0,
                         "kind": "position_open", "note": ""}],
            position={"security_id": "SH:601899", "name": "紫金矿业",
                      "quantity": 200.0, "average_price": 27.29,
                      "last_price": 26.38, "market_value": 5276.0},
        )
        out = build_account_overlay(raw)
        self.assertEqual(out["status"], "available")
        self.assertEqual(out["items"][0]["side"], "buy")
        self.assertEqual(out["items"][0]["price"], 27.29)
        self.assertEqual(out["holding"]["average_price"], 27.29)
        self.assertEqual(out["meta"]["account"], "real_main")
        self.assertEqual(out["meta"]["accounts"], ["real_main"])

    def test_partial_keeps_notes(self):
        out = build_account_overlay(self.raw(
            status="partial", notes=["当前为持仓导入/无逐笔操作：只能显示成本线，买入日期与价位不可推断"],
            position={"security_id": "SH:601899", "quantity": 200.0,
                      "average_price": 27.29, "last_price": None, "market_value": None,
                      "name": ""},
        ))
        self.assertEqual(out["status"], "partial")
        self.assertIsNone(out["holding"]["last_price"])
        self.assertIn("成本线", out["meta"]["notes"][0])

    def test_drops_rows_without_price(self):
        out = build_account_overlay(self.raw(operations=[
            {"date": "2026-11-12", "side": "buy", "price": None, "quantity": None},
            {"date": "2026-11-13", "side": "sell", "price": 28.0, "quantity": 100.0,
             "amount": 2800.0, "kind": "position_close"},
        ]))
        self.assertEqual(len(out["items"]), 1)
        self.assertEqual(out["items"][0]["side"], "sell")

    def test_empty_payload(self):
        out = build_account_overlay(self.raw(status="empty", notes=["没有持仓"]))
        self.assertEqual(out["items"], [])
        self.assertIsNone(out["holding"])


if __name__ == "__main__":
    unittest.main()
