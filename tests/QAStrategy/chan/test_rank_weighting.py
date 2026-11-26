"""Wave 5.3：资金分配顺序（rank_weighting）测试。"""
from __future__ import annotations

import random
import unittest

from . import _bootstrap  # noqa: F401
from .test_portfolio import Res, Sig, bars
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig, run_portfolio


class StrongSig(Sig):
    def __init__(self, dt, sig_type, strength):
        super().__init__(dt, sig_type)
        self.strength = strength


def build(strengths):
    out = {}
    for i, strength in enumerate(strengths):
        symbol = f"SZ00000{i}"
        series = bars(symbol, [10] * 6)
        out[symbol] = Res(series, [StrongSig(series[0].dt, "B3", strength)])
    return out


class TestRankWeighting(unittest.TestCase):
    def test_first_entry_is_strongest(self):
        results = build([0.2, 0.9, 0.5])
        cfg = PortfolioConfig(max_positions=1, initial_cash=100000, rank_weighting=True)
        pf = run_portfolio(results, cfg)
        buys = [t for t in pf.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].symbol, "SZ000001")

    def test_result_independent_of_insertion_order(self):
        strengths = [0.3, 0.8, 0.5, 0.9]
        base = build(strengths)
        cfg = PortfolioConfig(max_positions=2, initial_cash=100000, rank_weighting=True)
        reference = run_portfolio(base, cfg).to_dict()

        keys = list(base)
        rng = random.Random(11)
        for _ in range(3):
            rng.shuffle(keys)
            shuffled = {k: base[k] for k in keys}
            self.assertEqual(run_portfolio(shuffled, cfg).to_dict(), reference)

    def test_legacy_mode_keeps_existing_baseline(self):
        results = build([0.2, 0.9])
        cfg = PortfolioConfig(max_positions=1, initial_cash=100000)
        pf = run_portfolio(results, cfg)
        buys = [t for t in pf.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].symbol, "SZ000000")  # 默认仍按插入顺序


if __name__ == "__main__":
    unittest.main()
