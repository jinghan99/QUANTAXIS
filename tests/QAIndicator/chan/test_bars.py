"""包含处理测试（对应 C-2.1 ~ C-2.6）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.bars import NewBar, RawBar, remove_include, to_new_bars, validate_bars


def bar(i, o, h, l, c, vol=1.0, dt=None):
    return RawBar(
        symbol="T",
        dt=dt or datetime(2024, 1, 1) + timedelta(days=i),
        open=o,
        high=h,
        low=l,
        close=c,
        vol=vol,
        amount=vol,
        freq="D",
        idx=i,
    )


def nb(bar_):
    return NewBar.from_raw(bar_)


class TestInclude(unittest.TestCase):
    def test_up_merge(self):
        k1 = nb(bar(0, 9.5, 10.0, 9.0, 9.8))
        k2 = nb(bar(1, 9.8, 11.0, 9.5, 10.8))
        k3 = bar(2, 10.5, 10.9, 9.6, 10.0)  # 被 k2 包含
        merged, out = remove_include(k1, k2, k3)
        self.assertTrue(merged)
        self.assertAlmostEqual(out.high, 11.0)
        self.assertAlmostEqual(out.low, 9.6)  # 向上取低点较高者
        self.assertEqual(len(out.elements), 2)

    def test_down_merge(self):
        k1 = nb(bar(0, 11.5, 12.0, 11.0, 11.2))
        k2 = nb(bar(1, 11.2, 11.5, 9.0, 9.5))
        k3 = bar(2, 10.0, 11.4, 9.2, 9.8)  # 被 k2 包含
        merged, out = remove_include(k1, k2, k3)
        self.assertTrue(merged)
        self.assertAlmostEqual(out.high, 11.4)  # 向下取高点较低者
        self.assertAlmostEqual(out.low, 9.0)

    def test_no_include(self):
        k1 = nb(bar(0, 9.5, 10.0, 9.0, 9.8))
        k2 = nb(bar(1, 9.8, 11.0, 9.5, 10.8))
        k3 = bar(2, 10.8, 12.0, 10.5, 11.8)
        merged, out = remove_include(k1, k2, k3)
        self.assertFalse(merged)
        self.assertAlmostEqual(out.high, 12.0)

    def test_equal_high_uses_low_direction(self):
        k1 = nb(bar(0, 9.5, 10.0, 9.0, 9.8))
        k2 = nb(bar(1, 9.8, 10.0, 9.4, 9.7))
        k3 = bar(2, 9.6, 9.9, 9.5, 9.6)  # 与 k2 包含
        merged, out = remove_include(k1, k2, k3)
        self.assertTrue(merged)
        # k2.low(9.4) > k1.low(9.0) -> 向上处理
        self.assertAlmostEqual(out.low, 9.5)
        self.assertAlmostEqual(out.high, 10.0)

    def test_sequence_no_adjacent_include(self):
        bars = [
            bar(0, 9.5, 10.0, 9.0, 9.8),
            bar(1, 9.8, 11.0, 9.5, 10.8),
            bar(2, 10.5, 10.9, 9.6, 10.0),  # 被包含
            bar(3, 10.0, 11.5, 9.9, 11.2),
            bar(4, 11.2, 11.3, 10.8, 10.9),
        ]
        out = to_new_bars(bars)
        for a, b in zip(out, out[1:]):
            self.assertFalse(
                (a.high <= b.high and a.low >= b.low)
                or (a.high >= b.high and a.low <= b.low),
                f"仍存在相邻包含：{a} / {b}",
            )

    def test_validate_rejects_bad_ohlc(self):
        with self.assertRaises(ValueError):
            validate_bars([bar(0, 10.0, 9.0, 8.0, 9.5)])

    def test_validate_rejects_duplicate_dt(self):
        d = datetime(2024, 1, 1)
        with self.assertRaises(ValueError):
            validate_bars([bar(0, 9, 10, 8, 9, dt=d), bar(1, 9, 10, 8, 9, dt=d)])

    def test_open_close_taken_from_first_and_last(self):
        k1 = nb(bar(0, 9.5, 10.0, 9.0, 9.8))
        k2 = nb(bar(1, 9.8, 11.0, 9.5, 10.8))
        k3 = bar(2, 10.5, 10.9, 9.6, 10.0)
        _, out = remove_include(k1, k2, k3)
        self.assertAlmostEqual(out.open, 9.8)
        self.assertAlmostEqual(out.close, 10.0)


if __name__ == "__main__":
    unittest.main()
