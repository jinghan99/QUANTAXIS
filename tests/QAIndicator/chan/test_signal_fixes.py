"""P0 信号修复回归：二买依赖、一买去重、单中枢 P1。"""
from __future__ import annotations

from datetime import datetime, timedelta
import unittest

from . import _bootstrap  # noqa: F401
from chan.params import ChanParams
from chan.engine import apply_signal_lifecycle
from chan.signals import Signal, find_signals, mark_conflicts


class Seg:
    def __init__(self, direction, high, low, i):
        self.direction = direction
        self.high = high
        self.low = low
        self.sdt = datetime(2024, 1, 1) + timedelta(days=i * 10)
        self.edt = self.sdt + timedelta(days=9)
        self.start_pos = i * 10
        self.end_pos = i * 10 + 10
        self.start_price = low if direction > 0 else high
        self.end_price = high if direction > 0 else low


class ZS:
    def __init__(self, uid, start_index, end_index, zg, zd):
        self.uid = uid
        self.start_index = start_index
        self.end_index = end_index
        self.zg = zg
        self.zd = zd
        self.level = 1
        self.seg_cnt = end_index - start_index + 1
        self.sdt = datetime(2024, 1, 1)
        self.edt = datetime(2024, 3, 1)
        self.height = zg - zd
        self.dd = zd
        self.gg = zg


def base():
    segments = [
        Seg(1, 12.0, 9.0, 0),
        Seg(-1, 11.0, 8.0, 1),
        Seg(-1, 10.0, 7.0, 2),
        Seg(1, 9.5, 6.5, 3),
        Seg(-1, 9.0, 5.0, 4),   # B1: low=5.0
        Seg(1, 9.5, 6.0, 5),    # 上涨
    ]
    zones = [ZS("Z1", 0, 1, 12.0, 10.0), ZS("Z2", 3, 3, 8.0, 6.0)]
    hist = [0.0] * 90
    for i in range(20, 31):
        hist[i] = -55.0
    for i in range(40, 51):
        hist[i] = -1.0
    return segments, zones, hist


def with_pull(low: float):
    segments, zones, hist = base()
    segments.append(Seg(-1, 9.0, low, 6))
    return segments, zones, hist


class SignalFixTests(unittest.TestCase):
    def test_b2_requires_higher_low_than_b1(self):
        segments, zones, hist = with_pull(5.0)
        signals = find_signals(segments, zones, hist, ChanParams(), symbol="T", freq="D")
        self.assertEqual([s for s in signals if s.type == "B2"], [])

    def test_b2_created_when_low_is_higher(self):
        segments, zones, hist = with_pull(5.5)
        signals = find_signals(segments, zones, hist, ChanParams(), symbol="T", freq="D")
        b2 = [s for s in signals if s.type == "B2"]
        self.assertEqual(len(b2), 1)
        self.assertGreater(b2[0].price_trigger, 5.0)
        self.assertAlmostEqual(b2[0].signal_price, b2[0].price_trigger)

    def test_b1_dedup_same_zone(self):
        segments, zones, hist = base()
        segments += [Seg(1, 9.0, 6.2, 7), Seg(-1, 8.0, 4.5, 8)]
        for i in range(70, 81):
            hist[i] = -1.0
        signals = find_signals(segments, zones, hist, ChanParams(), symbol="T", freq="D")
        self.assertEqual(len([s for s in signals if s.type == "B1"]), 1)

    def test_weak_single_zone_is_p1(self):
        segments, zones, hist = base()
        signals = find_signals(segments, zones[:1], hist, ChanParams(), symbol="T", freq="D")
        self.assertEqual([s for s in signals if s.type == "B1"], [])
        self.assertEqual(len([s for s in signals if s.type == "P1"]), 1)


class ConflictTests(unittest.TestCase):
    def test_opposite_signals_within_window_conflict(self):
        bars = [type("B", (), {"dt": datetime(2024, 1, 1) + __import__("datetime").timedelta(days=i)})()
                for i in range(10)]
        buy = __import__("types").SimpleNamespace(
            uid="buy", direction=1, dt=bars[2].dt, dt_confirm=bars[2].dt, evidence={}, conflict_with=None)
        sell = __import__("types").SimpleNamespace(
            uid="sell", direction=-1, dt=bars[5].dt, dt_confirm=bars[5].dt, evidence={}, conflict_with=None)
        mark_conflicts([buy, sell], bars, window=5)
        self.assertEqual(buy.conflict_with, "sell")
        self.assertEqual(sell.conflict_with, "buy")
        self.assertTrue(buy.evidence["conflict"])

    def test_same_direction_or_far_has_no_conflict(self):
        bars = [type("B", (), {"dt": datetime(2024, 1, 1) + __import__("datetime").timedelta(days=i)})()
                for i in range(20)]
        a = __import__("types").SimpleNamespace(
            uid="a", direction=1, dt=bars[1].dt, dt_confirm=bars[1].dt, evidence={}, conflict_with=None)
        b = __import__("types").SimpleNamespace(
            uid="b", direction=1, dt=bars[2].dt, dt_confirm=bars[2].dt, evidence={}, conflict_with=None)
        c = __import__("types").SimpleNamespace(
            uid="c", direction=-1, dt=bars[15].dt, dt_confirm=bars[15].dt, evidence={}, conflict_with=None)
        mark_conflicts([a, b, c], bars, window=5)
        self.assertIsNone(a.conflict_with)
        self.assertIsNone(c.conflict_with)


class LifecycleTests(unittest.TestCase):
    def _bars(self, count, last_close=10.0):
        return [type("B", (), {"dt": datetime(2024, 1, 1) + __import__("datetime").timedelta(days=i),
                               "close": last_close})() for i in range(count)]

    def _signal(self, bars, confirm_index, invalidate=9.0, direction=1, status="pending"):
        return Signal(
            uid="sig", type="B1", direction=direction, freq="D",
            dt=bars[confirm_index].dt, price_trigger=10.0,
            price_invalidate=invalidate, strength=0.6, grade="normal",
            status=status, dt_confirm=bars[confirm_index].dt,
        )

    def test_close_below_invalidate_marks_invalidated(self):
        bars = self._bars(30, last_close=8.0)
        signal = self._signal(bars, 5)
        apply_signal_lifecycle([signal], bars, ChanParams())
        self.assertEqual(signal.status, "invalidated")
        self.assertEqual(signal.lifecycle[-1]["reason"], "close_beyond_invalidate")

    def test_old_confirmed_signal_expires(self):
        bars = self._bars(200, last_close=10.5)
        signal = self._signal(bars, 5)
        apply_signal_lifecycle([signal], bars, ChanParams(signal_ttl_bars=60))
        self.assertEqual(signal.status, "expired")
        self.assertEqual(signal.lifecycle[-1]["reason"], "beyond_signal_ttl")

    def test_recent_signal_stays_confirmed(self):
        bars = self._bars(60, last_close=10.5)
        signal = self._signal(bars, 50)
        apply_signal_lifecycle([signal], bars, ChanParams(signal_ttl_bars=60))
        self.assertEqual(signal.status, "confirmed")

    def test_ttl_zero_disables_expiry(self):
        bars = self._bars(200, last_close=10.5)
        signal = self._signal(bars, 5)
        apply_signal_lifecycle([signal], bars, ChanParams(signal_ttl_bars=0))
        self.assertEqual(signal.status, "confirmed")


if __name__ == "__main__":
    unittest.main()
