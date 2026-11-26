"""Wave 3：B1 严格趋势前置（b1_mode）与 ZS.level 测试。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.params import ChanParams
from chan.signals import find_signals
from chan.zs import _apply_upgrade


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
    def __init__(self, uid, start_index, end_index, zg, zd, level=1):
        self.uid = uid
        self.start_index = start_index
        self.end_index = end_index
        self.zg = zg
        self.zd = zd
        self.level = level
        self.seg_cnt = end_index - start_index + 1
        self.upgrade_by = ""
        self.dd = zd
        self.gg = zg
        self.sdt = datetime(2024, 1, 1)
        self.edt = datetime(2024, 3, 1)
        self.height = zg - zd


def fixture(b_inside: bool):
    segments = [
        Seg(1, 12.0, 9.0, 0, 0, 10),
        Seg(-1, 11.0, 8.0, 1, 10, 20),
        Seg(-1, 10.0, 7.0, 2, 20, 30),   # b（index 2）
        Seg(1, 9.5, 6.5, 3, 30, 40),
        Seg(-1, 9.0, 5.0, 4, 40, 50),    # c（index 4）
    ]
    # b_inside=True 时，第二个中枢把 b（index 2）包进去
    z1 = ZS("Z1", 0, 1, 12.0, 10.0)
    z2 = ZS("Z2", 2, 3, 8.0, 6.0) if b_inside else ZS("Z2", 3, 3, 8.0, 6.0)
    zones = [z1, z2]
    hist = [0.0] * 51
    # 进入中枢段（index 1）与 b 段（index 2）都给较强力度；
    # 新口径用“进入段 vs 离开段”比较，c 段更弱才成立。
    for i in range(10, 20):
        hist[i] = -5.0
    for i in range(20, 31):
        hist[i] = -55.0
    for i in range(40, 51):
        hist[i] = -1.0
    return segments, zones, hist


class TestB1Mode(unittest.TestCase):
    def _signals(self, mode, b_inside=False):
        segments, zones, hist = fixture(b_inside)
        params = ChanParams(zs_basis="bi", b1_mode=mode)
        return find_signals(segments, zones, hist, params, symbol="T", freq="D")

    def test_loose_keeps_b1(self):
        signals = self._signals("loose")
        self.assertEqual(len([s for s in signals if s.type == "B1"]), 1)

    def test_strict_trend_keeps_b1(self):
        signals = self._signals("strict")
        self.assertEqual(len([s for s in signals if s.type == "B1"]), 1)

    def test_strict_b_inside_zone_becomes_p1(self):
        signals = self._signals("strict", b_inside=True)
        self.assertEqual([s for s in signals if s.type == "B1"], [])
        p1 = [s for s in signals if s.type == "P1"]
        self.assertEqual(len(p1), 1)
        self.assertLessEqual(p1[0].strength, 0.3)

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            ChanParams(b1_mode="xxx").validate()


class TestZsLevel(unittest.TestCase):
    def test_level_not_incremented_chain(self):
        zones = [ZS("A", 0, 1, 10, 8), ZS("B", 2, 3, 10.5, 8.5), ZS("C", 4, 5, 11, 9)]
        _apply_upgrade(zones, ChanParams())
        self.assertEqual([z.level for z in zones], [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
