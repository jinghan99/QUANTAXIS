"""Universe filter tests for the trend ranking boards."""
import unittest
from datetime import date, timedelta

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAStrategy.trend.params import LAUNCH_20, LONG_60
from QUANTAXIS.QAStrategy.trend.universe import (board_of, filter_security,
                                                 limit_ratio,
                                                 previous_trading_day)


def business_days(end: str, count: int) -> list[str]:
    days = []
    current = date.fromisoformat(end)
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current -= timedelta(days=1)
    return list(reversed(days))


def make_bars(calendar: list[str], as_of: str, close_start=10.0) -> list[dict]:
    bars = []
    for index, day in enumerate(calendar):
        if day > as_of:
            continue
        close = close_start + 0.01 * index
        bars.append({
            "date": day, "close": close, "high": close + 0.2,
            "low": close - 0.2, "vol": 1000.0, "amount": 100_000_000.0,
        })
    return bars


def make_summary(calendar: list[str], as_of: str, **overrides) -> dict:
    summary = {
        "security_id": "SH:600000",
        "market": "SH",
        "code": "600000",
        "name": "浦发银行",
        "status": "completed",
        "first_date": calendar[-121],
        "last_date": as_of,
        "row_count": 1000,
    }
    summary.update(overrides)
    return summary


class UniverseFilterTests(unittest.TestCase):
    def setUp(self):
        self.as_of = "2026-11-25"
        self.calendar = business_days(self.as_of, 140)
        self.bars = make_bars(self.calendar, self.as_of)
        self.summary = make_summary(self.calendar, self.as_of)

    def test_healthy_security_passes(self):
        eligible, reason, details = filter_security(
            self.summary, self.bars, self.calendar, LONG_60, self.as_of)
        self.assertTrue(eligible, reason)
        self.assertIsNone(reason)
        self.assertGreaterEqual(details["listing_days"], 120)
        self.assertEqual(details["gap_days"], 0)
        self.assertEqual(details["suspended_days"], 0)
        self.assertGreater(details["amount20"], 30_000_000)

    def test_st_is_excluded(self):
        eligible, reason, _ = filter_security(
            {**self.summary, "name": "*ST测试"}, self.bars, self.calendar,
            LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "st")

    def test_stale_canonical_is_excluded(self):
        eligible, reason, _ = filter_security(
            {**self.summary, "last_date": self.calendar[-2]}, self.bars,
            self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "stale")

    def test_new_listing_is_excluded(self):
        eligible, reason, _ = filter_security(
            {**self.summary, "first_date": self.calendar[-100]}, self.bars,
            self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "listing")

    def test_suspension_limit_is_profile_specific(self):
        bars = [dict(bar) for bar in self.bars]
        for bar in bars[-10:-7]:
            bar["vol"] = 0.0
        eligible, reason, details = filter_security(
            self.summary, bars, self.calendar, LONG_60, self.as_of)
        self.assertTrue(eligible, reason)
        self.assertEqual(details["suspended_days"], 3)
        eligible, reason, _ = filter_security(
            self.summary, bars, self.calendar, LAUNCH_20, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "suspension")

    def test_data_gap_is_not_reported_as_suspension(self):
        gap_days = set(self.calendar[-40:-33])
        bars = [bar for bar in self.bars if bar["date"] not in gap_days]
        eligible, reason, details = filter_security(
            self.summary, bars, self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "data_gap")
        self.assertEqual(details["suspended_days"], 0)

    def test_liquidity_threshold(self):
        bars = [dict(bar, amount=1_000_000.0) for bar in self.bars]
        eligible, reason, _ = filter_security(
            self.summary, bars, self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "liquidity")

    def test_one_word_limit_boards_are_excluded(self):
        bars = [dict(bar) for bar in self.bars]
        for index in range(len(bars) - 3, len(bars)):
            previous = bars[index - 1]["close"]
            close = previous * 1.10
            bars[index].update({"close": close, "high": close, "low": close})
        eligible, reason, details = filter_security(
            self.summary, bars, self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "one_word")
        self.assertEqual(details["one_word_days"], 3)

    def test_today_suspension_is_excluded(self):
        bars = [dict(bar) for bar in self.bars]
        bars[-1]["vol"] = 0.0
        eligible, reason, _ = filter_security(
            self.summary, bars, self.calendar, LONG_60, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "suspended_today")

    def test_short_profile_needs_25_bars(self):
        bars = self.bars[-24:]
        eligible, reason, _ = filter_security(
            self.summary, bars, self.calendar, LAUNCH_20, self.as_of)
        self.assertFalse(eligible)
        self.assertEqual(reason, "insufficient_bars")

    def test_board_and_limit_ratio(self):
        self.assertEqual(board_of("SH", "600000"), "sh")
        self.assertEqual(board_of("SZ", "300001"), "cyb")
        self.assertEqual(board_of("SH", "688001"), "kcb")
        self.assertEqual(board_of("BJ", "920001"), "bj")
        self.assertEqual(limit_ratio("SH", "600000"), 0.10)
        self.assertEqual(limit_ratio("SH", "600000", "*ST测试"), 0.05)
        self.assertEqual(limit_ratio("SZ", "300001"), 0.20)
        self.assertEqual(limit_ratio("BJ", "920001"), 0.30)

    def test_previous_trading_day(self):
        self.assertEqual(previous_trading_day(self.calendar, self.as_of),
                         self.calendar[-2])


if __name__ == "__main__":
    unittest.main()
