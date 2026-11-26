"""线段测试（对应 C-5.x）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from ._bootstrap import zigzag
from chan.bars import to_new_bars
from chan.bi import find_bis
from chan.engine import analyze
from chan.fx import find_fxs
from chan.params import ChanParams
from chan.xd import build_xds, overlap3

POINTS = [10, 12, 10, 13, 11, 14, 12, 15, 13]


class TestXD(unittest.TestCase):
    def setUp(self):
        self.bars = to_new_bars(zigzag(POINTS, bars_per_leg=6))
        self.fxs = find_fxs(self.bars)
        self.bis = find_bis(self.bars, self.fxs, ChanParams())
        self.xds = build_xds(self.bis, ChanParams())

    def test_has_segments(self):
        self.assertGreaterEqual(len(self.xds), 1)

    def test_odd_bi_count(self):
        for xd in self.xds:
            self.assertEqual(len(xd.bis) % 2, 1, xd)

    def test_first_three_overlap(self):
        for xd in self.xds:
            self.assertTrue(overlap3(xd.bis), xd)

    def test_direction_consistent(self):
        for xd in self.xds:
            self.assertEqual(xd.bis[0].direction, xd.direction)
            self.assertEqual(xd.bis[-1].direction, xd.direction)

    def test_std_endpoints(self):
        for xd in self.xds:
            highs = [b.high for b in xd.bis]
            lows = [b.low for b in xd.bis]
            if xd.direction > 0:
                self.assertAlmostEqual(xd.std_start, min(lows))
                self.assertAlmostEqual(xd.std_end, max(highs))
            else:
                self.assertAlmostEqual(xd.std_start, max(highs))
                self.assertAlmostEqual(xd.std_end, min(lows))

    def test_segment_positions_in_range(self):
        n = len(self.bars)
        for xd in self.xds:
            self.assertGreaterEqual(xd.start_pos, 0)
            self.assertLess(xd.end_pos, n)
            self.assertLess(xd.start_pos, xd.end_pos)

    def test_engine_uses_xd(self):
        res = analyze(zigzag(POINTS, bars_per_leg=6))
        self.assertGreaterEqual(len(res.xds), 1)
        self.assertEqual(res.state, "available")


if __name__ == "__main__":
    unittest.main()
