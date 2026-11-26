"""多周期共振测试（P4-04）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.resonance import (
    coarse_state,
    resonance_signals,
    summarize,
)

T0 = datetime(2024, 1, 1)


def trend(kind, sdt, edt):
    return SimpleNamespace(kind=kind, sdt=sdt, edt=edt)


def zs(zg, zd, sdt):
    return SimpleNamespace(zg=zg, zd=zd, sdt=sdt)


def bar(dt, close):
    return SimpleNamespace(dt=dt, close=close)


def sig(t, dt, direction=1):
    return SimpleNamespace(
        type=t, direction=direction, dt=dt, dt_confirm=dt,
        price_trigger=10.0, price_invalidate=9.0, evidence={}, uid=f"{t}-{dt}",
    )


def result(trends, zs_list, signals, bars=None, freq="D", symbol="SH600000"):
    return SimpleNamespace(
        symbol=symbol, freq=freq, trends=trends, zs_list=zs_list,
        signals=signals, bars_raw=bars or [bar(T0 + timedelta(days=i), 10.0) for i in range(30)],
    )


class TestResonance(unittest.TestCase):
    def setUp(self):
        self.buy = sig("B1", T0 + timedelta(days=10))

    def test_up_trend_accepts(self):
        coarse = result([trend("上涨", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [])
        fine = result([], [], [self.buy], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].weight, 1.0)
        self.assertIn("coarse_up", out[0].reasons)

    def test_down_trend_rejects(self):
        coarse = result([trend("下跌", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [])
        fine = result([], [], [self.buy], freq="60m")
        self.assertEqual(resonance_signals(fine, coarse), [])

    def test_consolidation_discount(self):
        coarse = result([trend("盘整", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [])
        fine = result([], [], [self.buy], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertAlmostEqual(out[0].weight, 0.8)

    def test_coarse_bc_discount(self):
        s1 = sig("S1", T0 + timedelta(days=5), direction=-1)
        coarse = result([trend("上涨", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [s1])
        fine = result([], [], [self.buy], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertAlmostEqual(out[0].weight, 0.5)
        self.assertIn("coarse_bc_discount", out[0].reasons)

    def test_below_zs_extra_discount(self):
        coarse = result([trend("上涨", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)],
                        [], bars=[bar(T0 + timedelta(days=i), 7.0) for i in range(30)])
        fine = result([], [], [self.buy], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertAlmostEqual(out[0].weight, 0.5)
        self.assertIn("coarse_below_zs", out[0].reasons)

    def test_unknown_trend_discount(self):
        coarse = result([], [], [])
        fine = result([], [], [self.buy], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertAlmostEqual(out[0].weight, 0.5)
        self.assertIn("coarse_unknown", out[0].reasons)

    def test_sell_signal_passes(self):
        s3 = sig("S3", T0 + timedelta(days=10), direction=-1)
        coarse = result([trend("下跌", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [])
        fine = result([], [], [s3], freq="60m")
        out = resonance_signals(fine, coarse)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].direction, -1)

    def test_state(self):
        coarse = result([trend("上涨", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)],
                        [], bars=[bar(T0 + timedelta(days=i), 11.0) for i in range(30)])
        kind, pos = coarse_state(coarse, T0 + timedelta(days=10))
        self.assertEqual(kind, "上涨")
        self.assertEqual(pos, "inside")

    def test_summary(self):
        coarse = result([trend("上涨", T0, T0 + timedelta(days=20))],
                        [zs(12, 8, T0)], [])
        fine = result([], [], [self.buy, sig("S3", T0 + timedelta(days=12), -1)], freq="60m")
        out = resonance_signals(fine, coarse)
        s = summarize(out)
        self.assertEqual(s["total"], 2)
        self.assertEqual(s["buy"], 1)
        self.assertEqual(s["sell"], 1)


if __name__ == "__main__":
    unittest.main()
