"""Four-panel insight tests (alerts / events / backtest / probability)."""
import unittest
from datetime import date, timedelta

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAStrategy.dragon.contracts import DragonUnavailable
from QUANTAXIS.QAStrategy.dragon.insight import build_insight
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters


def _bars(closes):
    start = date(2026, 1, 1)
    return [Bar((start + timedelta(days=index)).isoformat(),
                close * 0.995, close * 1.02, close * 0.98, close, 1000.0, 100_000_000.0)
            for index, close in enumerate(closes)]


class InsightTests(unittest.TestCase):
    def test_four_panels_are_present(self):
        closes = [10.0 + index * 0.1 for index in range(40)]
        closes += [14.5, 13.5, 12.5, 12.0, 11.8, 11.5]
        result = build_insight(
            "SH:600000", _bars(closes), name="甲",
            parameters=DragonParameters(min_condition_samples=1))
        self.assertEqual(result["status"], "available")
        self.assertIn("alerts", result)
        self.assertIn("events", result)
        self.assertIn("backtest", result)
        self.assertIn("probability", result)
        self.assertEqual(set(result["probability"]["horizons"]),
                         {"1", "3", "5", "10", "20"})
        self.assertIn(result["backtest"]["status"], ("completed", "partial"))
        self.assertGreaterEqual(result["events"]["count"], 1)
        self.assertTrue(result["unavailable"])

    def test_probability_marks_small_samples_degraded(self):
        closes = [10.0] * 30 + [11.0, 10.0, 9.9]
        result = build_insight(
            "SH:600000", _bars(closes),
            parameters=DragonParameters(min_condition_samples=50))
        for key, horizon in result["probability"]["horizons"].items():
            self.assertEqual(horizon["basis"], "baseline")
            self.assertTrue(horizon["degraded"])
            self.assertIn("signal_stats", horizon)
            self.assertEqual(horizon["samples"],
                             result["probability"]["baseline"][key]["samples"])

    def test_buy_dates_override_generic_signal(self):
        closes = [10.0] * 40
        result = build_insight(
            "SH:600000", _bars(closes),
            buy_dates=["2026-01-02"], sell_dates=["2026-01-04"],
            parameters=DragonParameters(min_condition_samples=1))
        self.assertEqual(result["signal_basis"], "dragon_events")
        self.assertEqual(result["probability"]["signal_basis"], "dragon_events")
        self.assertEqual(len(result["backtest"]["trades"]), 1)
        self.assertEqual(result["backtest"]["trades"][0]["entry_date"], "2026-01-03")
        self.assertEqual(result["backtest"]["trades"][0]["exit_date"], "2026-01-05")

    def test_too_few_bars_raises_unavailable(self):
        with self.assertRaises(DragonUnavailable):
            build_insight("SH:600000", _bars([10.0, 10.1]))


if __name__ == "__main__":
    unittest.main()
