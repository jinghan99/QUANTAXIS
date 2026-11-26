"""分型与笔测试（对应 C-3.x / C-4.x）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from ._bootstrap import zigzag
from chan.bars import to_new_bars
from chan.bi import find_bis
from chan.fx import find_fxs
from chan.params import ChanParams

POINTS = [10, 12, 10, 13, 11, 14, 12]


class TestFX(unittest.TestCase):
    def setUp(self):
        self.bars = to_new_bars(zigzag(POINTS, bars_per_leg=6))
        self.fxs = find_fxs(self.bars)

    def test_fx_count(self):
        # 6 个转折点，最后一个在数据末端无法确认 -> 5 个分型
        self.assertEqual(len(self.fxs), 5)

    def test_fx_alternates(self):
        for a, b in zip(self.fxs, self.fxs[1:]):
            self.assertNotEqual(a.mark, b.mark)

    def test_top_is_higher_than_bottom(self):
        for a, b in zip(self.fxs, self.fxs[1:]):
            if a.mark == "G":
                self.assertGreater(a.fx, b.fx)
            else:
                self.assertLess(a.fx, b.fx)

    def test_strength_range(self):
        for fx in self.fxs:
            self.assertGreaterEqual(fx.strength, 0.0)
            self.assertLessEqual(fx.strength, 1.0)
            self.assertIn(fx.grade, ("weak", "normal", "strong"))


class TestBI(unittest.TestCase):
    def setUp(self):
        self.bars = to_new_bars(zigzag(POINTS, bars_per_leg=6))
        self.fxs = find_fxs(self.bars)

    def test_old_bi(self):
        bis = find_bis(self.bars, self.fxs, ChanParams(bi_mode="old"))
        self.assertEqual(len(bis), 4)
        for bi in bis:
            self.assertGreaterEqual(len(bi.bars), 7)

    def test_new_bi(self):
        bis = find_bis(self.bars, self.fxs, ChanParams(bi_mode="new"))
        self.assertGreater(len(bis), 0)

    def test_direction_alternates(self):
        bis = find_bis(self.bars, self.fxs, ChanParams())
        for a, b in zip(bis, bis[1:]):
            self.assertNotEqual(a.direction, b.direction)

    def test_shared_endpoint(self):
        bis = find_bis(self.bars, self.fxs, ChanParams())
        for a, b in zip(bis, bis[1:]):
            self.assertIs(a.fx_b, b.fx_a)
            self.assertEqual(a.edt, b.sdt)

    def test_price_direction_consistent(self):
        bis = find_bis(self.bars, self.fxs, ChanParams())
        for bi in bis:
            if bi.direction > 0:
                self.assertGreater(bi.end_price, bi.start_price)
                self.assertGreaterEqual(bi.high, bi.end_price)
            else:
                self.assertLess(bi.end_price, bi.start_price)
                self.assertLessEqual(bi.low, bi.end_price)

    def test_shared_endpoints_random_walks(self):
        """随机游走下的笔不变量：相邻笔共享端点、方向交替。"""
        import random

        rnd = random.Random(7)
        checked = 0
        for _ in range(20):
            pts = [10.0]
            for _ in range(15):
                step = rnd.choice([-1, 1]) * rnd.uniform(0.5, 1.8)
                pts.append(max(5.0, pts[-1] + step))
            bars = to_new_bars(zigzag(pts, bars_per_leg=6))
            bis = find_bis(bars, find_fxs(bars), ChanParams())
            for a, b in zip(bis, bis[1:]):
                self.assertEqual(a.edt, b.sdt)
                self.assertNotEqual(a.direction, b.direction)
                checked += 1
        self.assertGreater(checked, 0)

    def test_too_short_leg_rejected(self):
        # 每段 2 根 -> 无法满足 7 根成笔
        bars = to_new_bars(zigzag([10, 11, 10, 11], bars_per_leg=2))
        fxs = find_fxs(bars)
        bis = find_bis(bars, fxs, ChanParams())
        self.assertEqual(bis, [])


if __name__ == "__main__":
    unittest.main()
