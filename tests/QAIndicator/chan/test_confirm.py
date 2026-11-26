"""因果确认测试（防止前视偏差）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.signals import Signal, confirm_by_breakout


class Bar:
    def __init__(self, i, high, low):
        self.dt = datetime(2024, 1, 1) + timedelta(days=i)
        self.high = high
        self.low = low


class Sig:
    def __init__(self, dt, direction):
        self.dt = dt
        self.direction = direction
        self.dt_confirm = None
        self.type = "B1" if direction > 0 else "S1"


class TestConfirm(unittest.TestCase):
    def test_buy_confirms_on_breakout(self):
        bars = [Bar(0, 10, 9), Bar(1, 10.5, 9.5), Bar(2, 11, 10)]
        sig = Sig(bars[0].dt, 1)
        confirm_by_breakout([sig], bars)
        self.assertEqual(sig.dt_confirm, bars[1].dt)

    def test_sell_confirms_on_breakdown(self):
        bars = [Bar(0, 10, 9), Bar(1, 9.8, 8.5)]
        sig = Sig(bars[0].dt, -1)
        confirm_by_breakout([sig], bars)
        self.assertEqual(sig.dt_confirm, bars[1].dt)

    def test_never_confirmed(self):
        bars = [Bar(0, 10, 9), Bar(1, 9.9, 9.1)]
        sig = Sig(bars[0].dt, 1)
        confirm_by_breakout([sig], bars)
        self.assertIsNone(sig.dt_confirm)

    def test_confirm_not_before_signal(self):
        bars = [Bar(0, 10, 9), Bar(1, 9.5, 8.8), Bar(2, 10.2, 9.0)]
        sig = Sig(bars[0].dt, 1)
        confirm_by_breakout([sig], bars)
        self.assertGreater(sig.dt_confirm, sig.dt)


if __name__ == "__main__":
    unittest.main()
