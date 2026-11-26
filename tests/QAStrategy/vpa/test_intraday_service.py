"""60-minute service contracts with a synthetic input frame."""
from datetime import date, datetime, timezone
import sys
from pathlib import Path
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from vpa.parameters import VPAParameters
from vpa.service import ResearchService, validate_request

PARAMETERS = VPAParameters.load()


def hourly_frame(periods=180):
    days = pd.bdate_range(end="2026-11-06", periods=periods // 4)
    rows = []
    for day in days:
        for close_time in ("10:30", "11:30", "14:00", "15:00"):
            index = len(rows)
            close = 10 + 0.3 * ((index % 10) - 5) / 5 + index * 0.002
            rows.append({"datetime": f"{day.date().isoformat()} {close_time}",
                         "trade_date": day.date().isoformat(),
                         "open": close - 0.02, "high": close + 0.05, "low": close - 0.05,
                         "close": close, "volume": 100000.0 + index * 100,
                         "amount": close * (100000.0 + index * 100),
                         "adj": 1.0, "security_id": "SH:600000"})
    return pd.DataFrame(rows)


class FakeInputs:
    def __init__(self):
        self.frame = hourly_frame()
        self.db = None

    def load_intraday(self, security_id, start_date, end_date):
        return {
            "timeframe": "60min", "security_id": security_id, "security_name": "浦发银行",
            "security_source": "fixture", "raw_bars": self.frame,
            "calendar": {"sessions": tuple(sorted({date.fromisoformat(v)
                                                   for v in self.frame["trade_date"]})),
                         "data_version": "fixture_calendar",
                         "available_at": datetime(2026, 1, 1, tzinfo=timezone.utc)},
            "snapshot_id": "intraday-fixture", "snapshot_kind": "intraday",
            "raw_content_hash": "f" * 64,
            "available_at": datetime(2026, 11, 7, tzinfo=timezone.utc),
            "requested_start": start_date, "requested_end": end_date,
            "effective_start": self.frame["trade_date"].iloc[0],
            "effective_end": self.frame["trade_date"].iloc[-1],
            "bar_time": self.frame["datetime"].iloc[-1],
            "bar_date": self.frame["trade_date"].iloc[-1],
            "last_bar_time": "2026-11-06T15:00:00+08:00",
            "coverage": "full", "missing_days": [], "incomplete_days": [],
            "truncated": False, "price_basis": "daily_qfq_factor_applied",
            "volume_unit": "shares",
            "latest_raw": {"date": self.frame["datetime"].iloc[-1],
                           "close": float(self.frame["close"].iloc[-1]),
                           "previous_close": float(self.frame["close"].iloc[-2]),
                           "change_pct": 0.0},
        }


class FakeRepository:
    def ready(self):
        return True


class IntradayServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = ResearchService(FakeInputs(), FakeRepository(), PARAMETERS,
                                       owner_host="fixture_host")

    def tearDown(self):
        self.service.close()

    def test_chart_returns_60min_bars_and_bar_level_events(self):
        result = self.service.chart({
            "security_id": "SH:600000", "start_date": "2026-09-01",
            "end_date": "2026-11-06", "mode": "retrospective_reconstruction",
            "timeframe": "60min"})
        self.assertEqual(result["timeframe"], "60min")
        self.assertEqual(result["snapshot_kind"], "intraday")
        self.assertEqual(len(result["bars"]), 180)
        self.assertTrue(result["bars"][-1]["date"].endswith("+08:00"))
        self.assertEqual(result["analysis"]["metadata"]["timeframe"], "60min")
        self.assertIsNone(result["analysis"]["outlook"]["probability"])
        self.assertEqual(result["analysis"]["outlook"]["validation_status"],
                         "intraday_not_calibrated")

    def test_preflight_blocks_intraday_backtest_and_accepts_analysis(self):
        ready = self.service.preflight({
            "security_id": "SH:600000", "start_date": "2026-09-01",
            "end_date": "2026-11-06", "mode": "retrospective_reconstruction",
            "timeframe": "60min"})
        self.assertTrue(ready["analysis_ready"])
        self.assertFalse(ready["backtest_ready"])
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH:600000", "start_date": "2026-09-01",
                              "end_date": "2026-11-06", "kind": "replay",
                              "mode": "retrospective_reconstruction",
                              "timeframe": "60min", "request_id": "x"}, {})
        with self.assertRaises(ValueError):
            validate_request({"security_id": "SH:600000", "start_date": "2026-09-01",
                              "end_date": "2026-11-06", "mode": "pit",
                              "timeframe": "60min", "request_id": "x"}, {})


if __name__ == "__main__":
    unittest.main()
