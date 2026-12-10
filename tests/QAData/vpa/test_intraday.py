"""60-minute preparation/analysis contracts; synthetic bars only."""
from datetime import datetime
import math
import sys
from pathlib import Path
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from tests.QAData.vpa.test_contract import PARAMETERS, fixture
from vpa.contracts import InputUnavailable, RunContext, SHANGHAI
from vpa.intraday import analyze_intraday
from vpa.components import component

intraday = component("QAData", "intraday")


def frame(periods=180, adjust=1.0):
    days = pd.bdate_range(end="2026-11-06", periods=periods // 4)
    rows = []
    for day in days:
        for close_time in ("10:30", "11:30", "14:00", "15:00"):
            index = len(rows)
            close = 10 + 0.5 * math.sin(index * 2 * math.pi / 10) + index * 0.005
            volume = 100000.0 + 20000.0 * (1 + math.sin(index * 2 * math.pi / 7))
            rows.append({"datetime": f"{day.date().isoformat()} {close_time}",
                         "trade_date": day.date().isoformat(),
                         "open": close - 0.02, "high": close + 0.05, "low": close - 0.05,
                         "close": close, "volume": volume,
                         "amount": (close * volume),
                         "adj": adjust if index < len(rows) - 0 else 1.0,
                         "security_id": "SZ:000001"})
    rows[-1]["adj"] = 1.0
    return pd.DataFrame(rows)


class IntradayPreparationTests(unittest.TestCase):
    def test_prepares_bar_times_and_adjusts_prices(self):
        data = frame(adjust=0.8)
        for index in range(len(data) - 4):
            data.loc[index, "adj"] = 0.8
        prepared = intraday.prepare_intraday_bars(
            data, security_id="SZ:000001", parameters=PARAMETERS,
            as_of_datetime=datetime(2026, 11, 7, tzinfo=SHANGHAI))
        self.assertEqual(len(prepared), 180)
        self.assertIn("bar_time", prepared.columns)
        self.assertTrue(prepared["date"].iloc[-1].isoformat().endswith("15:00:00+08:00"))
        self.assertAlmostEqual(float(prepared["adj"].iloc[-1]), 1.0)
        self.assertAlmostEqual(float(prepared["open"].iloc[0]),
                               float(data["open"].iloc[0]) * 0.8)

    def test_midday_close_alias_is_normalised_to_1130(self):
        """源数据把上午收盘标成 13:00 时，必须归一到 11:30 而不是判为不可用。"""
        data = frame().assign(datetime=lambda value: value["datetime"].str.replace("11:30", "13:00"))
        prepared = intraday.prepare_intraday_bars(
            data, security_id="SZ:000001", parameters=PARAMETERS,
            as_of_datetime=datetime(2026, 11, 7, tzinfo=SHANGHAI))
        self.assertEqual(len(prepared), 180)
        midday = prepared[prepared["bar_time"].dt.strftime("%H:%M") == "11:30"]
        self.assertEqual(len(midday), 45)
        self.assertFalse((prepared["bar_time"].dt.hour == 13).any())

    def test_both_midday_labels_are_rejected_as_duplicates(self):
        data = frame()
        extra = data.iloc[[1]].copy()
        extra["datetime"] = extra["datetime"].str.replace("11:30", "13:00")
        combined = pd.concat([data, extra], ignore_index=True)
        with self.assertRaises(InputUnavailable):
            intraday.prepare_intraday_bars(
                combined, security_id="SZ:000001", parameters=PARAMETERS,
                as_of_datetime=datetime(2026, 11, 7, tzinfo=SHANGHAI))

    def test_requires_supported_close_times_and_future_exclusion(self):
        data = frame()
        with self.assertRaises(InputUnavailable):
            intraday.prepare_intraday_bars(
                data.assign(datetime=data["datetime"].str.replace("15:00", "15:30")),
                security_id="SZ:000001", parameters=PARAMETERS,
                as_of_datetime=datetime(2026, 11, 7, tzinfo=SHANGHAI))
        with self.assertRaises(InputUnavailable):
            intraday.prepare_intraday_bars(
                data, security_id="SZ:000001", parameters=PARAMETERS,
                as_of_datetime=datetime(2026, 10, 1, tzinfo=SHANGHAI))

    def test_analyzer_emits_datetime_events_without_daily_probability(self):
        data = frame()
        prepared = intraday.prepare_intraday_bars(
            data, security_id="SZ:000001", parameters=PARAMETERS,
            as_of_datetime=datetime(2026, 11, 7, tzinfo=SHANGHAI))
        context, _ = fixture()
        intraday_context = RunContext(
            "intraday-fixture", "dev", "vpa", "fixture_v1",
            prepared["date"].iloc[-1].date(),
            datetime.fromisoformat(prepared["date"].iloc[-1].isoformat()),
            tuple(sorted({value.date() for value in prepared["date"]})),
            context.calendar_evidence)
        result = analyze_intraday(intraday_context, prepared, PARAMETERS).to_dict()
        self.assertIn(result["status"], ("completed", "partial"))
        self.assertEqual(result["metadata"]["timeframe"], "60min")
        self.assertEqual(result["outlook"]["validation_status"], "intraday_not_calibrated")
        self.assertIsNone(result["outlook"]["probability"])
        self.assertGreater(len(result["events"]), 0)
        self.assertIn("T", result["events"][0]["observed_on"])


if __name__ == "__main__":
    unittest.main()
