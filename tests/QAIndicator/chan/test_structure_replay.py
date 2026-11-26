"""T1/T2：结构逐日前缀一致性与窗口起点无关（笔级）。"""
from __future__ import annotations

from datetime import datetime, timedelta
import unittest

from . import _bootstrap  # noqa: F401
from chan.bars import RawBar
from chan.engine import ChanEngine
from chan.params import ChanParams


def zigzag(points, bars_per_leg: int = 12):
    bars = []
    dt = datetime(2024, 1, 1)
    index = 0
    previous = float(points[0])
    for target in points[1:]:
        for step in range(1, bars_per_leg + 1):
            price = previous + (target - previous) * step / bars_per_leg
            open_ = previous + (target - previous) * (step - 0.5) / bars_per_leg
            bars.append(RawBar(
                symbol="T", dt=dt + timedelta(days=index),
                open=open_, high=max(open_, price) + 0.3,
                low=min(open_, price) - 0.3, close=price,
                vol=1000.0, amount=1000.0 * price, freq="D", idx=index,
            ))
            index += 1
        previous = target
    return bars


def series():
    points = [10.0]
    for index in range(1, 26):
        points.append(10 + (6 if index % 2 else 0) + index * 0.3)
    return zigzag(points)


def key(bar):
    return (bar.sdt, bar.edt, bar.direction,
            round(bar.start_price, 4), round(bar.end_price, 4))


class StructureReplayTests(unittest.TestCase):
    def setUp(self):
        self.bars = series()
        self.full = ChanEngine(ChanParams()).analyze(self.bars)

    def test_t1_closed_bis_do_not_repaint(self):
        full_keys = {key(bar) for bar in self.full.bis}
        for end in (150, 200, 250, 280):
            with self.subTest(end=end):
                prefix = ChanEngine(ChanParams()).analyze(self.bars[:end + 1])
                # 最后一笔仍可能延伸，只有其后已出现新笔才算锁定。
                locked = [bar for bar in prefix.bis[:-1] if bar.edt <= self.bars[end].dt]
                missing = [bar for bar in locked if key(bar) not in full_keys]
                self.assertEqual(missing, [])

    def test_t2_last_150_bars_invariant_to_start_shift(self):
        cutoff = self.bars[-150].dt
        base = {key(bar) for bar in self.full.bis if bar.sdt >= cutoff}
        for drop in (20, 40, 80):
            with self.subTest(drop=drop):
                shifted = ChanEngine(ChanParams()).analyze(self.bars[drop:])
                current = {key(bar) for bar in shifted.bis if bar.sdt >= cutoff}
                self.assertEqual(current, base)


def zone_series():
    oscillate = [10, 13, 11, 12.8, 10.6, 12.7, 10.8, 12.9, 11, 12.6,
                 10.9, 12.8, 11.2, 13, 11.1, 12.7, 10.8, 12.5, 10.5, 12.2, 10, 11.8]
    trend = [13.5, 16, 14.5, 17, 15, 18, 16, 19, 17, 20, 18, 21, 19, 22, 20, 23, 21, 24]
    return zigzag(oscillate + trend, bars_per_leg=8)


def zone_key(zone):
    return (zone.sdt, zone.edt, round(zone.zg, 4), round(zone.zd, 4))


class ZoneReplayTests(unittest.TestCase):
    def setUp(self):
        self.bars = zone_series()
        self.full = ChanEngine(ChanParams(zs_basis="bi")).analyze(self.bars)

    def test_t1_closed_zones_do_not_repaint(self):
        full_keys = {zone_key(zone) for zone in self.full.zs_list if not zone.is_open}
        self.assertTrue(full_keys)
        for end in (200, 240, 270, 300):
            with self.subTest(end=end):
                prefix = ChanEngine(ChanParams(zs_basis="bi")).analyze(self.bars[:end + 1])
                missing = [zone for zone in prefix.zs_list
                           if not zone.is_open and zone_key(zone) not in full_keys]
                self.assertEqual(missing, [])

    def test_t2_zones_in_last_window_invariant(self):
        cutoff = self.bars[-150].dt
        base = {zone_key(zone) for zone in self.full.zs_list if zone.sdt >= cutoff}
        self.assertTrue(base)
        for drop in (16, 32, 64):
            with self.subTest(drop=drop):
                shifted = ChanEngine(ChanParams(zs_basis="bi")).analyze(self.bars[drop:])
                current = {zone_key(zone) for zone in shifted.zs_list if zone.sdt >= cutoff}
                self.assertEqual(current, base)


if __name__ == "__main__":
    unittest.main()
