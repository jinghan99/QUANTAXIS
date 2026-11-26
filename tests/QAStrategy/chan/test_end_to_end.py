"""端到端：结构引擎 → 信号 → 回测。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar, analyze
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, run_backtest

# 与 doc/chan/demo 相同的确定性行情：震荡 -> 突破 -> 回抽（B3）-> 加速
POINTS = [
    10.0, 9.26, 10.46, 9.83, 9.56, 10.67, 9.92, 10.67,
    10.29, 10.9, 9.95, 9.85, 10.74, 10.48, 9.75, 11.03,
    10.93, 11.88, 12.53, 13.62, 13.11, 14.31, 13.8, 15.12,
    16.13, 16.7, 15.62, 15.82, 14.82, 15.55,
    16.8, 15.9, 17.2, 16.3, 17.8,
]


def build_bars(points, per=6, width=0.12):
    bars = []
    dt = datetime(2024, 1, 2, 9, 30)
    idx = 0
    prev = points[0]
    for target in points[1:]:
        for k in range(1, per + 1):
            price = prev + (target - prev) * k / per
            open_ = prev + (target - prev) * (k - 0.5) / per
            bars.append(
                RawBar(
                    symbol="DEMO",
                    dt=dt,
                    open=open_,
                    high=max(open_, price) + width,
                    low=min(open_, price) - width,
                    close=price,
                    vol=1000.0,
                    amount=1000.0 * price,
                    freq="D",
                    idx=idx,
                )
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target
    return bars


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.bars = build_bars(POINTS)
        self.result = analyze(self.bars)
        self.bt = run_backtest(self.result, StrategyConfig())

    def test_structure(self):
        self.assertGreaterEqual(len(self.result.xds), 1)
        self.assertGreaterEqual(len(self.result.zs_list), 1)
        self.assertGreaterEqual(len(self.result.signals), 1)

    def test_backtest_invariants(self):
        self.assertEqual(len(self.bt.equity), len(self.bars))
        self.assertGreaterEqual(self.bt.account.cash, 0.0)
        for t in self.bt.trades:
            self.assertEqual(t.shares % 100, 0)
            self.assertGreater(t.shares, 0)
            self.assertGreater(t.fee, 0)

    def test_trade_happened(self):
        buys = [t for t in self.bt.trades if t.side == "buy"]
        self.assertGreaterEqual(len(buys), 1)
        # 信号在 t 收盘，成交在 t+1 开盘
        sig_dt = [s.dt for s in self.result.signals if s.type == "B3"][0]
        self.assertGreater(buys[0].dt, sig_dt)

    def test_metrics_shape(self):
        d = self.bt.metrics.to_dict()
        for key in ("total_return", "max_drawdown", "trade_count", "exposure_ratio"):
            self.assertIn(key, d)


if __name__ == "__main__":
    unittest.main()
