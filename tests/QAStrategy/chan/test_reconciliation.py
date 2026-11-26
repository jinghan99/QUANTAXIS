"""A4 净值对账测试（纯计算，不连库）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.metrics import reconcile_portfolio
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig, run_portfolio


def make_bars(symbol, closes, start_day=0, skip=()):
    """``skip`` 指定缺失的交易日下标（用于模拟停牌）。"""
    out = []
    for i, close in enumerate(closes):
        if i in skip:
            continue
        out.append(
            RawBar(
                symbol=symbol,
                dt=datetime(2024, 1, 1) + timedelta(days=start_day + i),
                open=close,
                high=close,
                low=close,
                close=close,
                vol=1000.0,
                amount=1e9,
                freq="D",
                idx=len(out),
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


class Res:
    def __init__(self, bars_, signals):
        self.symbol = bars_[0].symbol
        self.bars_raw = bars_
        self.signals = signals


class TestReconciliation(unittest.TestCase):
    def test_buy_hold_sell_residual_is_zero(self):
        bars = make_bars("SZ000001", [10, 10.5, 11, 10.8, 11.2])
        results = {"SZ000001": Res(bars, [Sig(bars[0].dt, "B3"), Sig(bars[2].dt, "S1")])}
        pf = run_portfolio(
            results, PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.5)
        )
        recon = reconcile_portfolio(
            pf.dates, pf.equity, pf.trades, {"SZ000001": bars}
        )
        self.assertLess(abs(recon["residual"]), 1e-6)
        self.assertEqual(recon["residual_ratio"], 0.0)
        self.assertAlmostEqual(
            recon["total_equity_change"],
            recon["mark_to_market"] + recon["trade_gap"] - recon["fees"],
            places=2,
        )

    def test_suspension_day_is_carried_at_last_close(self):
        """停牌日不产生伪残差：持仓按最后已知收盘估值。"""
        bars = make_bars("SZ000001", [10, 10.5, 11, 10.8, 11.2, 11.6], skip=(3,))
        results = {"SZ000001": Res(bars, [Sig(bars[0].dt, "B3")])}
        pf = run_portfolio(
            results, PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.5)
        )
        recon = reconcile_portfolio(
            pf.dates, pf.equity, pf.trades, {"SZ000001": bars}
        )
        self.assertLess(abs(recon["residual"]), 1e-6)
        self.assertLess(recon["max_abs_daily_residual"], 1e-6)

    def test_multi_symbol_with_fees(self):
        a = make_bars("SZ000001", [10, 10.2, 10.4, 10.1, 10.6])
        b = make_bars("SZ000002", [20, 19.5, 20.5, 21, 20.8])
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B1")]),
        }
        pf = run_portfolio(
            results,
            PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5),
        )
        recon = reconcile_portfolio(
            pf.dates, pf.equity, pf.trades,
            {"SZ000001": a, "SZ000002": b},
        )
        self.assertLess(abs(recon["residual"]), 1e-6)
        self.assertGreater(recon["fees"], 0)
        self.assertEqual(len(recon["daily"]), len(pf.dates) - 1)


if __name__ == "__main__":
    unittest.main()
