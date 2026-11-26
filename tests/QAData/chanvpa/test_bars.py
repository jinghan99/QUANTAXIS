"""ChanVPA 序列适配测试（纯计算，不连库、不触发顶层包）。"""
from __future__ import annotations

from datetime import date, datetime
import unittest

import pandas as pd

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAData.chanvpa.bars import (
    ChanVpaBarsError,
    assert_series_match,
    frame_fingerprint,
    normalize_security_id,
    slice_as_of,
    to_raw_bars,
)

SECURITY = "SH:600000"


def make_frame(rows: int = 3, *, security: str = SECURITY) -> pd.DataFrame:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)][:rows]
    records = []
    for index, day in enumerate(days):
        close = 10.0 + index
        records.append({
            "date": day,
            "security_id": security,
            "open": close - 0.2,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 1_000_000.0 + index,
            "amount": 10_000_000.0 + index,
        })
    if not records:
        return pd.DataFrame(columns=[
            "date", "security_id", "open", "high", "low", "close", "volume", "amount",
        ])
    return pd.DataFrame.from_records(records)


class SecurityIdTests(unittest.TestCase):
    def test_accepts_colon_and_plain_forms(self):
        self.assertEqual(normalize_security_id("SH600000"), "SH:600000")
        self.assertEqual(normalize_security_id("sh:600000"), "SH:600000")
        self.assertEqual(normalize_security_id(" bj:830799 "), "BJ:830799")

    def test_rejects_invalid_identity(self):
        for value in ("600000", "SH60000", "HK:00700", "", None):
            with self.subTest(value=value), self.assertRaises(ChanVpaBarsError):
                normalize_security_id(value)


class ToRawBarsTests(unittest.TestCase):
    def test_converts_ohlcv_and_metadata(self):
        bars = to_raw_bars(make_frame(), security_id=SECURITY)
        self.assertEqual(len(bars), 3)
        first = bars[0]
        self.assertEqual(first.symbol, "SH600000")
        self.assertEqual(first.dt, datetime(2024, 1, 2, 0, 0))
        self.assertEqual(first.idx, 0)
        self.assertEqual(first.freq, "D")
        self.assertAlmostEqual(first.close, 10.0)
        self.assertAlmostEqual(first.vol, 1_000_000.0)
        self.assertEqual([bar.idx for bar in bars], [0, 1, 2])
        self.assertEqual(bars[-1].dt.date(), date(2024, 1, 4))

    def test_accepts_plain_security_form(self):
        bars = to_raw_bars(make_frame(security="SH600000"), security_id="SH:600000")
        self.assertEqual(bars[0].symbol, "SH600000")

    def test_rejects_identity_mismatch(self):
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(make_frame(), security_id="SZ:000001")

    def test_rejects_timestamp_dates(self):
        frame = make_frame()
        frame["date"] = pd.to_datetime(frame["date"])
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_duplicate_or_unordered_dates(self):
        frame = make_frame()
        frame.loc[2, "date"] = date(2024, 1, 3)
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_missing_columns(self):
        frame = make_frame().drop(columns=["amount"])
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_empty_frame(self):
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(make_frame(0), security_id=SECURITY)

    def test_rejects_illegal_ohlc(self):
        frame = make_frame()
        frame.loc[0, "high"] = frame.loc[0, "low"] - 1
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_nonpositive_volume_and_amount(self):
        for column in ("volume", "amount"):
            with self.subTest(column=column):
                frame = make_frame()
                frame.loc[1, column] = 0.0
                with self.assertRaises(ChanVpaBarsError):
                    to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_nonfinite_values(self):
        frame = make_frame()
        frame.loc[1, "close"] = float("nan")
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(frame, security_id=SECURITY)

    def test_rejects_non_share_volume_unit(self):
        with self.assertRaises(ChanVpaBarsError):
            to_raw_bars(make_frame(), security_id=SECURITY, volume_unit="100-share lots")


class AsOfTests(unittest.TestCase):
    def test_slice_excludes_future_rows(self):
        frame = make_frame()
        selected = slice_as_of(frame, date(2024, 1, 3))
        self.assertEqual(len(selected), 2)
        self.assertEqual(selected["date"].iloc[-1], date(2024, 1, 3))

    def test_slice_requires_as_of_to_be_last_row(self):
        with self.assertRaises(ChanVpaBarsError):
            slice_as_of(make_frame(), date(2024, 1, 10))

    def test_slice_rejects_non_date(self):
        with self.assertRaises(ChanVpaBarsError):
            slice_as_of(make_frame(), "2024-01-03")  # type: ignore[arg-type]


class SeriesIntegrityTests(unittest.TestCase):
    def test_assert_series_match_on_equal_series(self):
        frame = make_frame()
        bars = to_raw_bars(frame, security_id=SECURITY)
        assert_series_match(frame, bars)

    def test_assert_series_match_detects_drift(self):
        frame = make_frame()
        bars = to_raw_bars(frame, security_id=SECURITY)
        bars[1].close += 0.5
        with self.assertRaises(ChanVpaBarsError):
            assert_series_match(frame, bars)

    def test_fingerprint_is_stable_and_value_sensitive(self):
        frame = make_frame()
        self.assertEqual(frame_fingerprint(frame), frame_fingerprint(frame.copy(deep=True)))
        frame.loc[0, "close"] += 0.01
        self.assertNotEqual(frame_fingerprint(frame), frame_fingerprint(make_frame()))


if __name__ == "__main__":
    unittest.main()
