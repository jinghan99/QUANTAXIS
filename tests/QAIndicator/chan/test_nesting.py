"""区间套递归测试（P2-11）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.nesting import nested_confirm
from chan.signals import Signal

T0 = datetime(2024, 1, 1)


class FakeResult:
    def __init__(self, signals):
        self.signals = signals


def mk_signal(sig_type, dt, c_sdt, c_edt, price=10.0):
    return Signal(
        uid=f"{sig_type}-{dt}",
        type=sig_type,
        direction=1 if sig_type.startswith("B") else -1,
        freq="D",
        dt=dt,
        price_trigger=price,
        price_invalidate=price - 1,
        strength=0.5,
        grade="normal",
        evidence={"c_sdt": c_sdt.isoformat(sep=" "), "c_edt": c_edt.isoformat(sep=" ")},
    )


def bars(n=80, start=0):
    from chan.bars import RawBar

    return [
        RawBar("T", T0 + timedelta(days=start + i), 10, 10.5, 9.5, 10, 1, 1, "D", i)
        for i in range(n)
    ]


class TestNesting(unittest.TestCase):
    def setUp(self):
        self.sig = mk_signal("B1", T0 + timedelta(days=90), T0, T0 + timedelta(days=70))

    def test_all_levels_confirm(self):
        def analyzer(window, params=None):
            return FakeResult([mk_signal("B1", window[-1].dt, window[0].dt, window[-1].dt)])

        res = nested_confirm(
            self.sig,
            [("D", bars(80, 0)), ("60m", bars(80, 0))],
            min_bars=10,
            analyzer=analyzer,
        )
        self.assertTrue(res.confirmed)
        self.assertEqual(res.levels_confirmed, 2)
        self.assertAlmostEqual(res.confidence, 1.0)
        self.assertEqual(len(res.steps), 2)
        self.assertEqual(res.steps[0].signal_type, "B1")

    def test_second_level_missing(self):
        calls = {"n": 0}

        def analyzer(window, params=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResult([mk_signal("B1", window[-1].dt, window[0].dt, window[-1].dt)])
            return FakeResult([])

        res = nested_confirm(
            self.sig,
            [("D", bars(80, 0)), ("60m", bars(80, 0))],
            min_bars=10,
            analyzer=analyzer,
        )
        self.assertFalse(res.confirmed)
        self.assertEqual(res.levels_confirmed, 1)
        self.assertAlmostEqual(res.confidence, 0.5)
        self.assertTrue(any("无同向" in n for n in res.notes))

    def test_window_too_short(self):
        sig = mk_signal("B1", T0, T0, T0 + timedelta(days=2))
        res = nested_confirm(sig, [("D", bars(80, 0))], analyzer=lambda w: FakeResult([]))
        self.assertFalse(res.confirmed)
        self.assertEqual(res.levels_checked, 1)
        self.assertTrue(any("低于" in n for n in res.notes))

    def test_missing_c_range(self):
        sig = mk_signal("B1", T0, T0, T0)
        sig.evidence = {}
        res = nested_confirm(sig, [("D", bars(80, 0))], analyzer=lambda w: FakeResult([]))
        self.assertEqual(res.levels_checked, 0)
        self.assertTrue(any("缺少" in n for n in res.notes))

    def test_second_level_uses_first_c_range(self):
        seen = []

        def analyzer(window, params=None):
            seen.append((window[0].dt, window[-1].dt))
            return FakeResult(
                [mk_signal("B1", window[-1].dt, window[0].dt, window[-5].dt)]
            )

        nested_confirm(self.sig, [("D", bars(80, 0)), ("60m", bars(80, 0))], min_bars=10, analyzer=analyzer)
        self.assertEqual(len(seen), 2)
        # 第二级的窗口应落在第一级信号给出的 c 区间内
        self.assertLessEqual(seen[1][1], seen[0][1])

    def test_to_dict(self):
        def analyzer(window, params=None):
            return FakeResult([mk_signal("B1", window[-1].dt, window[0].dt, window[-1].dt)])

        res = nested_confirm(self.sig, [("D", bars(80, 0))], min_bars=10, analyzer=analyzer)
        d = res.to_dict()
        for key in ("confirmed", "confidence", "steps", "notes"):
            self.assertIn(key, d)


if __name__ == "__main__":
    unittest.main()
