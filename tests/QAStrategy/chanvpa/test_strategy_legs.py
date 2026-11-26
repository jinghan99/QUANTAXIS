"""B2 笔定位测试（纯计算，不连库）。"""
from __future__ import annotations

from datetime import date, datetime, time
from types import SimpleNamespace
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chanvpa.strategy import locate_b2_legs


def bi(direction, start_day, end_day):
    return SimpleNamespace(
        direction=direction,
        sdt=datetime.combine(start_day, time.min),
        edt=datetime.combine(end_day, time.min),
    )


CONFIRM = date(2024, 3, 20)


class LocateLegsTests(unittest.TestCase):
    def test_picks_last_down_leg_before_confirmation(self):
        bis = [
            bi(1, date(2024, 1, 1), date(2024, 1, 10)),
            bi(-1, date(2024, 1, 11), date(2024, 1, 15)),
            bi(1, date(2024, 1, 16), date(2024, 2, 1)),
            bi(-1, date(2024, 2, 2), date(2024, 2, 10)),   # 回调
            bi(1, date(2024, 2, 11), date(2024, 3, 25)),   # 确认之后才完成
        ]
        pullback, up, prior, count = locate_b2_legs(bis, CONFIRM)
        self.assertEqual(pullback.edt.date(), date(2024, 2, 10))
        self.assertEqual(up.edt.date(), date(2024, 2, 1))
        self.assertEqual(prior.edt.date(), date(2024, 1, 15))
        self.assertEqual(count, 2)

    def test_ignores_legs_completed_after_confirmation(self):
        bis = [
            bi(1, date(2024, 1, 1), date(2024, 1, 10)),
            bi(-1, date(2024, 1, 11), date(2024, 3, 21)),
        ]
        pullback, up, _, count = locate_b2_legs(bis, CONFIRM)
        self.assertIsNone(pullback)
        self.assertIsNone(up)
        self.assertEqual(count, 0)

    def test_no_down_leg_returns_empty(self):
        bis = [bi(1, date(2024, 1, 1), date(2024, 1, 10))]
        self.assertEqual(locate_b2_legs(bis, CONFIRM), (None, None, None, 0))

    def test_down_leg_without_prior_up_returns_none_up(self):
        bis = [bi(-1, date(2024, 1, 11), date(2024, 1, 15))]
        pullback, up, prior, count = locate_b2_legs(bis, CONFIRM)
        self.assertIsNotNone(pullback)
        self.assertIsNone(up)
        self.assertIsNone(prior)
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
