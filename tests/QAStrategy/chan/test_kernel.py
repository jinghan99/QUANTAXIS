"""Wave 6：共享撮合内核测试（portfolio 与 paper 同一实现）。"""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.kernel import build_state
from QUANTAXIS.QAStrategy.chan.paper import simulate
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig, run_portfolio


def bars(symbol, closes, start=0):
    out = []
    for i, close in enumerate(closes):
        out.append(
            RawBar(
                symbol=symbol,
                dt=datetime(2024, 5, 1) + timedelta(days=start + i),
                open=close,
                high=close,
                low=close,
                close=close,
                vol=1000.0,
                amount=1e9,
                freq="D",
                idx=i,
            )
        )
    return out


class Sig:
    def __init__(self, dt, sig_type):
        self.dt = dt
        self.type = sig_type
        self.direction = 1 if sig_type.startswith("B") else -1
        self.price_invalidate = 0.0
        self.uid = f"{sig_type}-{dt}"
        self.dt_confirm = dt
        self.evidence = {}


class Res:
    def __init__(self, bars_, signals):
        self.symbol = bars_[0].symbol
        self.bars_raw = bars_
        self.signals = signals


def fixture():
    a = bars("SZ000001", [10, 10, 11, 12, 10.5, 10])
    b = bars("SZ000002", [20, 20.2, 21, 20.5, 21.5, 21])
    return {
        "SZ000001": Res(a, [Sig(a[0].dt, "B3"), Sig(a[3].dt, "S1")]),
        "SZ000002": Res(b, [Sig(b[0].dt, "B1")]),
    }


class TestResume(unittest.TestCase):
    """账户续跑：分段运行必须与一次性运行逐笔一致。"""

    def _fixture(self):
        a = bars("SZ000001", [10, 10, 11, 12, 10.5, 10, 9.8])
        b = bars("SZ000002", [20, 20.2, 21, 20.5, 21.5, 21, 20.8])
        return {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3"), Sig(a[3].dt, "S1")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B1")]),
        }

    def test_split_run_matches_single_run(self):
        results = self._fixture()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5,
                              sell_types=("S1",))
        full = simulate(results, cfg)
        first = simulate(results, cfg, end=date(2024, 5, 2))
        second = simulate(results, cfg, start=date(2024, 5, 3),
                          resume=first["account"])
        combined = [
            (t.dt, t.side, t.shares, round(t.price, 6), t.reason, t.symbol)
            for t in first["trades"] + second["trades"]
        ]
        expected = [
            (t.dt, t.side, t.shares, round(t.price, 6), t.reason, t.symbol)
            for t in full["trades"]
        ]
        self.assertEqual(combined, expected)

    def test_account_state_roundtrip_fields(self):
        results = self._fixture()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        out = simulate(results, cfg, end=date(2024, 5, 1))
        account = out["account"]
        self.assertEqual(account["cash"], 200_000.0 - sum(
            t.amount + t.fee for t in out["trades"] if t.side == "buy"
        ) + 0.0)
        for item in account["holdings"].values():
            self.assertIn("buy_date", item)
            self.assertIn("entry_zs_zg", item)

    def test_missing_signal_on_resume_is_recorded(self):
        results = self._fixture()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2)
        first = simulate(results, cfg, end=date(2024, 5, 1))
        state = build_state(results, cfg, start=date(2024, 5, 2))
        broken = dict(first["account"])
        broken["pending_buy"] = [{"symbol": "SZ000001", "uid": "missing-uid"}]
        state.restore(broken)
        self.assertEqual(state.pending_buy, [])
        self.assertTrue(any(r["reason"] == "resume_signal_missing" for r in state.rejections))


class TestKernelLambda(unittest.TestCase):
    def test_state_matches_run_portfolio(self):
        results = fixture()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5,
                              sell_types=("S1",))
        state = build_state(results, cfg)
        for day in state.calendar:
            state.execute_day(day)
        reference = run_portfolio(results, cfg)
        self.assertEqual(state.dates, reference.dates)
        self.assertEqual(state.equity, reference.equity)
        self.assertEqual(state.holdings_count, reference.holdings_count)
        self.assertEqual(
            [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in state.trades],
            [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in reference.trades],
        )

    def test_paper_matches_kernel_orders_and_equity(self):
        results = fixture()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5,
                              sell_types=("S1",))
        out = simulate(results, cfg)
        reference = run_portfolio(results, cfg)
        self.assertEqual(out["equity"], reference.equity)

        state = build_state(results, cfg)
        for day in state.calendar:
            state.execute_day(day)
        self.assertEqual(out["pending_orders"], state.open_orders())

    def test_window_filter_excludes_symbols(self):
        results = fixture()
        cfg = PortfolioConfig()
        # 2024-05 的 bar 全部被 2024-06 起的窗口裁掉 → 无交易日
        with self.assertRaises(ValueError):
            build_state(results, cfg, start=date(2024, 6, 1))
        state = build_state(results, cfg, start=date(2024, 5, 3))
        self.assertEqual(state.calendar[0], date(2024, 5, 3))

    def test_empty_results_rejected(self):
        with self.assertRaises(ValueError):
            build_state({}, PortfolioConfig())


if __name__ == "__main__":
    unittest.main()
