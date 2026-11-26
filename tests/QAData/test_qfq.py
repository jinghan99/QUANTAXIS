"""QFQ series construction contracts; synthetic fixtures only."""
import sys
from pathlib import Path
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from run._bootstrap import configure_backend  # noqa: E402

configure_backend("dev")
from QUANTAXIS.QAData.qfq import build_qfq_rows  # noqa: E402


def bars(periods=30, slope=0.1):
    days = pd.bdate_range(end="2026-10-30", periods=periods)
    rows = []
    for index, day in enumerate(days):
        close = 10 + slope * index
        rows.append({"market": "SH", "code": "600000", "security_id": "SH:600000",
                     "date": day.date().isoformat(), "open": close - 0.1,
                     "high": close + 0.2, "low": close - 0.2, "close": close,
                     "vol": 1000.0, "amount": close * 100000,
                     "source": "fixture", "fetched_at": "2026-11-01T00:00:00+00:00"})
    return rows


class BuildTests(unittest.TestCase):
    def test_series_preserves_dates_and_anchor(self):
        raw = bars()
        rows = build_qfq_rows(raw, [], raw[-1]["date"], "snap", "fixture_algo")
        self.assertEqual([row["date"] for row in rows], [row["date"] for row in raw])
        self.assertAlmostEqual(rows[-1]["adj"], 1.0, places=12)
        for row, source in zip(rows, raw):
            self.assertAlmostEqual(row["close"], source["close"], places=9)
            self.assertEqual(row["snapshot_id"], "snap")
            self.assertEqual(row["algorithm"], "fixture_algo")
            self.assertEqual(row["units"], {"price": "CNY", "vol": "100-share lots", "amount": "CNY"})
        self.assertEqual(len({row["raw_version"] for row in rows}), 1)
        self.assertEqual(len({row["actions_version"] for row in rows}), 1)

    def test_dividend_reanchors_prefix(self):
        raw = bars()
        actions = [{"date": raw[10]["date"], "category": 1, "fenhong": 0.5,
                    "peigu": 0, "peigujia": 0, "songzhuangu": 0}]
        rows = build_qfq_rows(raw, actions, raw[-1]["date"], "snap", "fixture_algo")
        self.assertLess(rows[0]["adj"], 1.0)
        self.assertAlmostEqual(rows[-1]["adj"], 1.0, places=12)
        self.assertLess(rows[0]["close"], raw[0]["close"])

    def test_empty_and_duplicate_actions_are_explicit_errors(self):
        with self.assertRaises(ValueError):
            build_qfq_rows([], [], "2026-10-30", "snap", "algo")
        raw = bars()
        actions = [
            {"date": raw[10]["date"], "category": 1, "fenhong": 0.5},
            {"date": raw[10]["date"], "category": 1, "fenhong": 0.2},
        ]
        with self.assertRaises(ValueError):
            build_qfq_rows(raw, actions, raw[-1]["date"], "snap", "algo")


if __name__ == "__main__":
    unittest.main()
