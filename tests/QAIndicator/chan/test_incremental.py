"""增量引擎测试（对应 P1-15 / P1-40：增量结果 == 全量重算）。"""
from __future__ import annotations

import unittest
from datetime import timedelta

from . import _bootstrap  # noqa: F401
from ._bootstrap import zigzag
from chan.engine import ChanEngine, analyze

POINTS = [10, 12, 10, 13, 11, 14, 12, 15, 13, 16, 14, 17]


class TestIncremental(unittest.TestCase):
    def setUp(self):
        self.bars = zigzag(POINTS, bars_per_leg=6)

    def test_each_prefix_matches_full(self):
        engine = ChanEngine()
        for i in range(1, len(self.bars) + 1):
            inc = engine.update_bar(self.bars[i - 1])
            full = analyze(self.bars[:i])
            self.assertEqual(
                inc.to_dict(),
                full.to_dict(),
                f"prefix={i} 增量与全量不一致",
            )

    def test_same_dt_extension(self):
        engine = ChanEngine()
        for bar in self.bars[:-1]:
            engine.update_bar(bar)

        last = self.bars[-1]
        changed = type(last)(
            symbol=last.symbol,
            dt=last.dt,
            open=last.open,
            high=last.high + 0.5,
            low=last.low,
            close=last.close + 0.4,
            vol=last.vol,
            amount=last.amount,
            freq=last.freq,
            idx=last.idx,
        )
        inc = engine.update_bar(changed)

        expected_bars = list(self.bars[:-1]) + [changed]
        full = analyze(expected_bars)
        self.assertEqual(inc.to_dict(), full.to_dict())

    def test_out_of_order_rejected(self):
        engine = ChanEngine()
        for bar in self.bars[:10]:
            engine.update_bar(bar)
        with self.assertRaises(ValueError):
            engine.update_bar(self.bars[3])

    def test_replay_snapshots(self):
        engine = ChanEngine()
        snaps = engine.replay(self.bars)
        self.assertEqual(len(snaps), len(self.bars))
        for i, snap in enumerate(snaps, start=1):
            self.assertEqual(snap.to_dict(), analyze(self.bars[:i]).to_dict())

    def test_reset(self):
        engine = ChanEngine()
        engine.replay(self.bars)
        engine.reset()
        self.assertIsNone(engine.result)
        self.assertEqual(engine.bars_raw, [])


if __name__ == "__main__":
    unittest.main()
