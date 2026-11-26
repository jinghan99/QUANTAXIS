"""Scoring, EMA and hysteresis tests for the trend ranking boards."""
import unittest

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAStrategy.trend.params import LAUNCH_20, LONG_60
from QUANTAXIS.QAStrategy.trend.scoring import add_sync_tag, score_pool


def row(security_id: str, f1: float, f2: float, f3: float,
        close: float = 12.0, ma20: float = 10.0,
        slope: float = 0.2, r2: float = 0.7, er: float = 0.4) -> dict:
    return {
        "security_id": security_id,
        "market": "SH",
        "code": security_id.split(":")[1],
        "name": security_id,
        "board": "sh",
        "f1": f1,
        "f2": f2,
        "f3": f3,
        "ma_score": f3,
        "close": close,
        "ma5": 11.0,
        "ma10": 10.8,
        "ma20": ma20,
        "ma60": 10.2,
        "slope_annual": slope,
        "r2": r2,
        "er": er,
        "amount20": 100_000_000.0,
    }


class ScoringTests(unittest.TestCase):
    def test_raw_score_uses_confirmed_weights_and_percentile_ranks(self):
        rows = [
            row("SH:600001", 0.1, 0.1, 0.25),
            row("SH:600002", 0.2, 0.2, 0.5),
            row("SH:600003", 0.3, 0.3, 1.0),
        ]
        scored = score_pool(rows, LONG_60)
        by_id = {item["security_id"]: item for item in scored}
        self.assertAlmostEqual(by_id["SH:600001"]["raw_score"], 6.25, places=2)
        self.assertAlmostEqual(by_id["SH:600002"]["raw_score"], 50.0, places=2)
        self.assertAlmostEqual(by_id["SH:600003"]["raw_score"], 100.0, places=2)
        self.assertEqual(by_id["SH:600003"]["rank"], 1)
        self.assertEqual(by_id["SH:600002"]["rank"], 2)
        self.assertEqual(by_id["SH:600001"]["rank"], 3)
        self.assertTrue(by_id["SH:600003"]["strong"])
        self.assertTrue(by_id["SH:600003"]["strong_entry"])
        self.assertIn("强趋势入选", by_id["SH:600003"]["tags"])

    def test_ema_uses_previous_day_score(self):
        rows = [
            row("SH:600001", 0.1, 0.1, 0.25),
            row("SH:600002", 0.2, 0.2, 0.5),
            row("SH:600003", 0.3, 0.3, 1.0),
        ]
        previous = {"SH:600003": {"ema3_score": 60.0, "in_strong_list": False}}
        scored = score_pool(rows, LONG_60, previous, use_history=True)
        top = {item["security_id"]: item for item in scored}["SH:600003"]
        self.assertAlmostEqual(top["trend_score"], 80.0, places=2)
        self.assertTrue(top["strong"])
        self.assertTrue(top["strong_entry"])

    def test_hysteresis_keeps_yesterday_strong_name(self):
        rows = [
            row("SH:600001", 0.1, 0.1, 0.25),
            row("SH:600002", 0.2, 0.2, 0.5),
            row("SH:600003", 0.3, 0.3, 1.0),
        ]
        previous = {"SH:600003": {"ema3_score": 70.0, "in_strong_list": True}}
        scored = score_pool(rows, LONG_60, previous, use_history=True)
        top = {item["security_id"]: item for item in scored}["SH:600003"]
        self.assertAlmostEqual(top["trend_score"], 85.0, places=2)
        self.assertTrue(top["strong"])
        self.assertFalse(top["strong_entry"])
        self.assertIn("连续在榜", top["tags"])

    def test_hysteresis_exits_below_65(self):
        rows = [row("SH:600001", 0.1, 0.1, 0.25)]
        previous = {"SH:600001": {"ema3_score": 50.0, "in_strong_list": True}}
        scored = score_pool(rows, LONG_60, previous, use_history=True)
        self.assertAlmostEqual(scored[0]["trend_score"], 46.88, places=2)
        self.assertFalse(scored[0]["strong"])
        self.assertNotIn("连续在榜", scored[0]["tags"])

    def test_watch_band_and_ma_tag(self):
        rows = [row("SH:600001", 0.2, 0.2, 1.0, slope=0.1, r2=0.7)]
        previous = {"SH:600001": {"ema3_score": 77.5, "in_strong_list": False}}
        scored = score_pool(rows, LONG_60, previous, use_history=True)
        self.assertAlmostEqual(scored[0]["trend_score"], 70.0, places=2)
        self.assertFalse(scored[0]["strong"])
        self.assertIn("临界观察", scored[0]["tags"])
        self.assertIn("均线多头(4/4)", scored[0]["tags"])

    def test_launch_profile_uses_its_own_threshold(self):
        rows = [row("SH:600001", 0.2, 0.2, 1.0, er=0.40)]
        scored = score_pool(rows, LAUNCH_20)
        # 0.40 is below the launch ER tag threshold (0.50).
        self.assertNotIn("高平滑度(ER≥0.50)", scored[0]["tags"])
        rows = [row("SH:600001", 0.2, 0.2, 1.0, er=0.55)]
        scored = score_pool(rows, LAUNCH_20)
        self.assertIn("高平滑度(ER≥0.50)", scored[0]["tags"])

    def test_sync_tag_marks_launch_rows_in_long_strong_list(self):
        launch = [row("SH:600001", 0.2, 0.2, 1.0)]
        add_sync_tag(launch, [{"security_id": "SH:600001", "in_strong_list": True}])
        self.assertIn("中期趋势同步", launch[0]["tags"])
        launch = [row("SH:600002", 0.2, 0.2, 1.0)]
        add_sync_tag(launch, [{"security_id": "SH:600001", "in_strong_list": True}])
        self.assertNotIn("中期趋势同步", launch[0].get("tags", []))

    def test_empty_pool_returns_empty(self):
        self.assertEqual(score_pool([], LONG_60), [])


if __name__ == "__main__":
    unittest.main()
