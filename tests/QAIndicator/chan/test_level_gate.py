"""B3 级别闸门测试（默认关闭）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.params import ChanParams
from chan.signals import find_signals


class Seg:
    def __init__(self, direction, high, low, i, start_pos, end_pos):
        self.direction = direction
        self.high = high
        self.low = low
        self.sdt = datetime(2024, 1, 1) + timedelta(days=i * 10)
        self.edt = self.sdt + timedelta(days=9)
        self.start_pos = start_pos
        self.end_pos = end_pos
        self.start_price = low if direction > 0 else high
        self.end_price = high if direction > 0 else low


class ZS:
    def __init__(self, uid, end_index, zg, zd):
        self.uid = uid
        self.end_index = end_index
        self.zg = zg
        self.zd = zd
        self.sdt = datetime(2024, 1, 1)
        self.edt = datetime(2024, 3, 1)
        self.height = zg - zd


def fixture():
    segments = [
        Seg(1, 12.0, 9.0, 0, 0, 10),
        Seg(-1, 11.0, 8.0, 1, 10, 20),
        Seg(-1, 10.0, 7.0, 2, 20, 30),   # b：前一同向段
        Seg(1, 9.5, 6.5, 3, 30, 40),
        Seg(-1, 9.0, 6.0, 4, 40, 50),    # c：创新低且力度更弱
    ]
    zones = [ZS("Z1", 1, 10.0, 8.0), ZS("Z2", 3, 10.0, 8.0)]
    hist = [0.0] * 51
    for i in range(20, 31):
        hist[i] = -5.0      # b 段力度大
    for i in range(40, 51):
        hist[i] = -1.0      # c 段力度小
    return segments, zones, hist


class TestB1LevelGate(unittest.TestCase):
    def _signals(self, params, higher=None):
        segments, zones, hist = fixture()
        return find_signals(
            segments, zones, hist, params, symbol="TEST", freq="D",
            higher_direction=higher,
        )

    def test_off_by_default_keeps_b1(self):
        signals = self._signals(ChanParams())
        b1 = [s for s in signals if s.type == "B1"]
        self.assertEqual(len(b1), 1)
        self.assertEqual(b1[0].evidence["zs_count"], 2)

    def test_gate_requires_min_zs(self):
        signals = self._signals(ChanParams(b1_level_gate=True, b1_min_zs=3))
        self.assertEqual([s for s in signals if s.type == "B1"], [])

    def test_gate_passes_with_enough_zs(self):
        signals = self._signals(ChanParams(b1_level_gate=True, b1_min_zs=2))
        self.assertEqual(len([s for s in signals if s.type == "B1"]), 1)

    def test_higher_direction_filters_bearish(self):
        signals = self._signals(
            ChanParams(b1_level_gate=True, b1_min_zs=2), higher=-1
        )
        self.assertEqual([s for s in signals if s.type == "B1"], [])

    def test_higher_direction_allows_neutral_and_up(self):
        for higher in (0, 1):
            signals = self._signals(
                ChanParams(b1_level_gate=True, b1_min_zs=2), higher=higher
            )
            self.assertEqual(
                len([s for s in signals if s.type == "B1"]), 1, msg=str(higher)
            )

    def test_higher_direction_ignored_when_gate_off(self):
        signals = self._signals(ChanParams(), higher=-1)
        self.assertEqual(len([s for s in signals if s.type == "B1"]), 1)

    def test_min_zs_validation(self):
        with self.assertRaises(ValueError):
            ChanParams(b1_min_zs=10).validate()


if __name__ == "__main__":
    unittest.main()
