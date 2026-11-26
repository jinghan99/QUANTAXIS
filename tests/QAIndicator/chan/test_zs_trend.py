"""中枢、走势类型与买卖点几何测试（对应 C-6 / C-7 / C-9）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.params import ChanParams
from chan.signals import find_signals
from chan.trend import classify_trends
from chan.zs import build_zs_seq, z_n


class Seg:
    """测试用的最小走势段（鸭子类型，与 BI 接口一致）。"""

    def __init__(self, direction, high, low, i=0):
        self.direction = direction
        self.high = high
        self.low = low
        self.sdt = datetime(2024, 1, 1) + timedelta(days=i * 5)
        self.edt = self.sdt + timedelta(days=4)
        self.start_price = low if direction > 0 else high
        self.end_price = high if direction > 0 else low


def zs_case():
    return [
        Seg(1, 12.0, 10.0, 0),
        Seg(-1, 11.5, 10.5, 1),
        Seg(1, 12.5, 10.2, 2),
    ]


class TestZS(unittest.TestCase):
    def test_basic_three_segments(self):
        zs = build_zs_seq(zs_case(), ChanParams())
        self.assertEqual(len(zs), 1)
        z = zs[0]
        self.assertAlmostEqual(z.zg, 12.0)
        self.assertAlmostEqual(z.zd, 10.2)
        self.assertAlmostEqual(z.zz, (12.0 + 10.2) / 2)
        self.assertEqual(z.seg_cnt, 3)
        self.assertTrue(z.is_open)

    def test_extension(self):
        segs = zs_case() + [Seg(-1, 11.0, 10.4, 3)]
        zs = build_zs_seq(segs, ChanParams())
        self.assertEqual(len(zs), 1)
        self.assertEqual(zs[0].seg_cnt, 4)

    def test_break_creates_new_zone(self):
        segs = zs_case() + [
            Seg(1, 14.0, 12.1, 3),
            Seg(-1, 13.8, 13.0, 4),
            Seg(1, 14.2, 13.2, 5),
            Seg(-1, 13.9, 13.1, 6),
        ]
        zs = build_zs_seq(segs, ChanParams())
        self.assertEqual(len(zs), 2)
        self.assertLess(zs[0].zg, zs[1].zd)

    def test_invalid_when_flat(self):
        segs = [
            Seg(1, 11.0, 10.0, 0),
            Seg(-1, 10.2, 10.1, 1),
            Seg(1, 10.3, 10.0, 2),
        ]
        zs = build_zs_seq(segs, ChanParams())
        # 第三段与区间几乎无重叠时不应产生中枢
        for z in zs:
            self.assertGreater(z.zg, z.zd)

    def test_z_n_length(self):
        segs = zs_case() + [Seg(-1, 11.0, 10.4, 3)]
        z = build_zs_seq(segs, ChanParams())[0]
        self.assertEqual(len(z_n(z)), z.seg_cnt)

    def test_first3_mode_differs(self):
        segs = [
            Seg(1, 12.0, 10.0, 0),
            Seg(-1, 11.5, 10.5, 1),
            Seg(1, 12.5, 10.2, 2),
        ]
        a = build_zs_seq(segs, ChanParams(zs_mode="first2_z"))[0]
        b = build_zs_seq(segs, ChanParams(zs_mode="first3"))[0]
        # first2_z 只用第 1、3 段；first3 会因第 2 段更窄而收紧区间
        self.assertAlmostEqual(a.zg, 12.0)
        self.assertAlmostEqual(a.zd, 10.2)
        self.assertAlmostEqual(b.zg, 11.5)
        self.assertAlmostEqual(b.zd, 10.5)


class TestTrend(unittest.TestCase):
    def test_single_zone_is_consolidation(self):
        zs = build_zs_seq(zs_case(), ChanParams())
        trends = classify_trends(zs)
        self.assertEqual(len(trends), 1)
        self.assertEqual(trends[0].kind, "盘整")

    def test_up_trend(self):
        segs = zs_case() + [
            Seg(1, 14.0, 12.1, 3),
            Seg(-1, 13.8, 13.0, 4),
            Seg(1, 14.2, 13.2, 5),
        ]
        zs = build_zs_seq(segs, ChanParams())
        trends = classify_trends(zs)
        self.assertEqual(trends[0].kind, "上涨")

    def test_down_trend(self):
        segs = [
            Seg(-1, 14.0, 12.0, 0),
            Seg(1, 13.5, 12.5, 1),
            Seg(-1, 13.8, 11.5, 2),
            Seg(1, 11.0, 10.2, 3),
            Seg(-1, 10.6, 9.8, 4),
            Seg(1, 10.4, 9.9, 5),
        ]
        zs = build_zs_seq(segs, ChanParams())
        trends = classify_trends(zs)
        self.assertEqual(trends[0].kind, "下跌")


class TestSignals(unittest.TestCase):
    def test_b3(self):
        segs = zs_case() + [
            Seg(1, 13.0, 12.05, 3),   # 向上离开中枢
            Seg(-1, 12.8, 12.3, 4),   # 回抽不破 ZG=12.0
        ]
        zs = build_zs_seq(segs, ChanParams())
        hist = [0.1] * 40
        sigs = find_signals(segs, zs, hist, ChanParams(), "TEST", "D")
        b3 = [s for s in sigs if s.type == "B3"]
        self.assertEqual(len(b3), 1)
        s = b3[0]
        self.assertAlmostEqual(s.price_trigger, 12.3, places=4)
        self.assertAlmostEqual(s.price_invalidate, 12.0, places=4)
        self.assertEqual(s.status, "pending")

    def test_b3_requires_pullback_above_zg(self):
        segs = zs_case() + [
            Seg(1, 13.0, 12.05, 3),
            Seg(-1, 12.2, 11.9, 4),  # 回抽跌破 ZG -> 不成立
        ]
        zs = build_zs_seq(segs, ChanParams())
        sigs = find_signals(segs, zs, [0.1] * 40, ChanParams(), "TEST", "D")
        self.assertEqual([s for s in sigs if s.type == "B3"], [])

    def test_s3(self):
        segs = [
            Seg(-1, 12.0, 10.0, 0),
            Seg(1, 11.5, 10.5, 1),
            Seg(-1, 11.8, 10.2, 2),
            Seg(-1, 10.0, 9.0, 3),   # 向下离开
            Seg(1, 9.6, 9.2, 4),     # 回抽不破 ZD
        ]
        zs = build_zs_seq(segs, ChanParams())
        sigs = find_signals(segs, zs, [0.1] * 40, ChanParams(), "TEST", "D")
        self.assertEqual(len([s for s in sigs if s.type == "S3"]), 1)

    def test_signal_uid_stable(self):
        segs = zs_case() + [Seg(1, 13.0, 12.05, 3), Seg(-1, 12.8, 12.3, 4)]
        zs = build_zs_seq(segs, ChanParams())
        a = find_signals(segs, zs, [0.1] * 40, ChanParams(), "TEST", "D")
        b = find_signals(segs, zs, [0.1] * 40, ChanParams(), "TEST", "D")
        self.assertEqual([x.uid for x in a], [x.uid for x in b])


if __name__ == "__main__":
    unittest.main()
