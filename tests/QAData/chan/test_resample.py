"""周线聚合测试。"""
from __future__ import annotations

import unittest
from datetime import datetime

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAData.chan.resample import resample_weekly


def b(dt, o, h, l, c, v=1.0):
    return RawBar("T", dt, o, h, l, c, v, v * c, "D", 0)


class TestResample(unittest.TestCase):
    def test_ohlc_and_volume(self):
        bars = [
            b(datetime(2024, 1, 1), 10, 11, 9, 10.5, 2),   # 周一
            b(datetime(2024, 1, 3), 10.5, 12, 10, 11.5, 3),  # 周三
            b(datetime(2024, 1, 8), 11.5, 12, 11, 11.8, 4),  # 下周一
        ]
        w = resample_weekly(bars)
        self.assertEqual(len(w), 2)
        self.assertAlmostEqual(w[0].open, 10)
        self.assertAlmostEqual(w[0].high, 12)
        self.assertAlmostEqual(w[0].low, 9)
        self.assertAlmostEqual(w[0].close, 11.5)
        self.assertAlmostEqual(w[0].vol, 5)
        self.assertEqual(w[0].freq, "W")
        # 聚合不改变最后一根的时间
        self.assertEqual(w[0].dt, datetime(2024, 1, 3))

    def test_empty(self):
        self.assertEqual(resample_weekly([]), [])

    def test_single_bar(self):
        w = resample_weekly([b(datetime(2024, 1, 1), 10, 11, 9, 10.5)])
        self.assertEqual(len(w), 1)
        self.assertAlmostEqual(w[0].close, 10.5)


if __name__ == "__main__":
    unittest.main()
