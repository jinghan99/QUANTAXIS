"""Wave 6：模拟盘账户快照（成交回放）测试。"""
from __future__ import annotations

import json
import tempfile
from datetime import timedelta
import unittest
from datetime import date, datetime
from pathlib import Path

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.broker import Trade
from QUANTAXIS.QAStrategy.chan.paper_job import (
    account_snapshot,
    close_job,
    latest_account,
    write_account_snapshot,
)
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig


def trade(side, shares, price, fee=0.0, symbol="SH600000", peak=0.0):
    return Trade(
        dt=datetime(2026, 11, 13, 15, 0), side=side, shares=shares, price=price,
        amount=price * shares, fee=fee, reason="B1", symbol=symbol, peak_price=peak,
    )


class TestAccountSnapshot(unittest.TestCase):
    def test_empty_account(self):
        snap = account_snapshot({"trades": []}, 100000.0)
        self.assertEqual(snap["status"], "available")
        self.assertEqual(snap["cash"], 100000.0)
        self.assertEqual(snap["holdings"], {})

    def test_buy_then_partial_sell(self):
        trades = [
            trade("buy", 1000, 10.0, fee=5.0, peak=10.5),
            trade("sell", 400, 12.0, fee=3.0),
        ]
        snap = account_snapshot({"trades": trades}, 100000.0)
        self.assertEqual(snap["status"], "available")
        expected_cash = 100000.0 - (10000 + 5) + (4800 - 3)
        self.assertAlmostEqual(snap["cash"], expected_cash, places=4)
        holding = snap["holdings"]["SH600000"]
        self.assertEqual(holding["shares"], 600)
        self.assertAlmostEqual(holding["cost"], (10000 + 5) * 0.6, places=4)

    def test_full_sell_clears_position(self):
        snap = account_snapshot(
            {"trades": [trade("buy", 100, 10.0), trade("sell", 100, 11.0)]}, 10000.0
        )
        self.assertEqual(snap["holdings"], {})
        self.assertAlmostEqual(snap["cash"], 10000.0 + 100.0, places=4)

    def test_sell_without_position_is_degraded(self):
        snap = account_snapshot({"trades": [trade("sell", 100, 10.0)]}, 10000.0)
        self.assertEqual(snap["status"], "degraded")
        self.assertTrue(snap["problems"])

    def test_snapshot_file_written(self):
        out = {"run_id": "RUN1", "digest": "abc", "trades": [trade("buy", 100, 10.0)]}
        with tempfile.TemporaryDirectory() as tmp:
            payload = write_account_snapshot(out, 10000.0, date(2026, 11, 13), tmp)
            path = Path(tmp) / "RUN1" / "account_2026-11-13.json"
            self.assertTrue(path.exists())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["as_of"], "2026-11-13")
            self.assertEqual(saved["status"], "available")
            self.assertEqual(payload["holdings"]["SH600000"]["shares"], 100)


class TestCloseJobResume(unittest.TestCase):
    """Wave 6：收盘作业写账户快照，次日 ``resume=True`` 可续跑。"""

    def _results(self):
        from QUANTAXIS.QAIndicator.chan import RawBar

        out = {}
        for i, closes in enumerate(([10, 10, 11, 12], [20, 20.2, 21, 20.5])):
            symbol = f"SZ00000{i}"
            series = [
                RawBar(
                    symbol=symbol,
                    dt=datetime(2026, 11, 10) + timedelta(days=j),
                    open=c, high=c, low=c, close=c, vol=1e3, amount=1e9,
                    freq="D", idx=j,
                )
                for j, c in enumerate(closes)
            ]
            out[symbol] = _Res(series)
        return out

    def test_second_day_resumes_previous_account(self):
        cfg = PortfolioConfig(initial_cash=100_000, max_positions=2, trail_pct=0.5)
        results = self._results()
        with tempfile.TemporaryDirectory() as tmp:
            first = close_job(results, cfg, date(2026, 11, 10), tmp)
            self.assertTrue(first["account"]["holdings"] >= 0)
            account = latest_account(tmp, date(2026, 11, 11))
            self.assertIsNotNone(account)
            self.assertIn("cash", account)
            second = close_job(results, cfg, date(2026, 11, 11), tmp, resume=True)
            self.assertTrue(second["account"]["resumed"])
            self.assertEqual(second["account"]["cash"], round(second["account"]["cash"], 4))


class _FakeStore:
    def __init__(self):
        self.orders = []
        self.accounts = []
        self.fills = []

    def save_orders(self, payload):
        self.orders.append(payload)

    def save_account(self, payload, account_state=None):
        self.accounts.append((payload, account_state))

    def save_fills(self, payload):
        self.fills.append(payload)


class TestCloseJobStore(unittest.TestCase):
    """D4：启用 store 时台账必须落库，且 account_state 完整。"""

    def _results(self):
        from QUANTAXIS.QAIndicator.chan import RawBar

        symbol = "SZ000001"
        closes = [10, 10, 11, 12]
        series = [
            RawBar(symbol=symbol, dt=datetime(2026, 11, 10) + timedelta(days=j),
                   open=c, high=c, low=c, close=c, vol=1e3, amount=1e9, freq="D", idx=j)
            for j, c in enumerate(closes)
        ]
        return {symbol: _Res(series)}

    def test_close_job_persists(self):
        cfg = PortfolioConfig(initial_cash=100_000, max_positions=1)
        store = _FakeStore()
        with tempfile.TemporaryDirectory() as tmp:
            close_job(self._results(), cfg, date(2026, 11, 10), tmp, store=store)
        self.assertEqual(len(store.orders), 1)
        self.assertEqual(len(store.accounts), 1)
        _, state = store.accounts[0]
        self.assertIn("holdings", state)
        self.assertIn("cash", state)

    def test_confirm_job_persists(self):
        from QUANTAXIS.QAStrategy.chan.paper_job import confirm_job

        cfg = PortfolioConfig(initial_cash=100_000, max_positions=1)
        store = _FakeStore()
        with tempfile.TemporaryDirectory() as tmp:
            confirm_job(self._results(), cfg, date(2026, 11, 11),
                        date(2026, 11, 10), tmp, store=store)
        self.assertEqual(len(store.fills), 1)
        self.assertIn("status", store.fills[0])


class _Sig:
    def __init__(self, dt):
        self.dt = dt
        self.dt_confirm = dt
        self.type = "B3"
        self.direction = 1
        self.price_invalidate = 0.0
        self.uid = f"B3-{dt}"
        self.strength = 0.6
        self.evidence = {}


class _Res:
    def __init__(self, series):
        self.symbol = series[0].symbol
        self.bars_raw = series
        self.signals = [_Sig(series[0].dt)]


if __name__ == "__main__":
    unittest.main()
