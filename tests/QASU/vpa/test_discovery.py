"""Pure ranking contracts for VPA hot securities; no database or market writes."""
from datetime import date, datetime
import sys
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from vpa.components import component

discovery = component("QASU", "discovery")


class ScoreTests(unittest.TestCase):
    def test_position_weight_exceeds_single_view(self):
        today = date(2026, 11, 8)
        positions = discovery.score_security(4, 0, None, today)
        views = discovery.score_security(0, 4, None, today)
        self.assertGreater(positions, views)
        self.assertGreater(views, 0)

    def test_recency_bonus_is_bounded(self):
        today = date(2026, 11, 8)
        recent = discovery.score_security(1, 0, "2026-11-06T10:00:00+00:00", today)
        month = discovery.score_security(1, 0, "2026-10-20T10:00:00+00:00", today)
        stale = discovery.score_security(1, 0, "2026-01-01T10:00:00+00:00", today)
        self.assertAlmostEqual(recent - month, 1.0, places=6)
        self.assertAlmostEqual(month - stale, 1.0, places=6)

    def test_invalid_activity_is_ignored(self):
        today = date(2026, 11, 8)
        self.assertEqual(discovery.score_security(0, 0, None, today), 0.0)
        self.assertEqual(discovery.score_security(0, 0, "not-a-date", today), 0.0)


class RankingTests(unittest.TestCase):
    def test_merge_sort_limit_and_bad_identity(self):
        today = date(2026, 11, 8)
        positions = [
            {"_id": "SH:600000", "count": 2, "last_at": "2026-11-07T09:00:00+00:00", "models": ["backtest"]},
            {"_id": "SH:601899", "count": 1, "last_at": "2026-09-01T09:00:00+00:00", "models": ["realtime"]},
            {"_id": "bad-id", "count": 9, "last_at": "2026-11-08T09:00:00+00:00", "models": []},
        ]
        views = [{"_id": "SZ:000001", "count": 5, "last_at": "2026-11-08T09:00:00+00:00"}]
        profiles = {"SH:600000": "浦发银行", "SH:601899": "紫金矿业", "SZ:000001": "平安银行"}
        quotes = {"SH:600000": {"date": "2026-11-06", "close": 10.02}}
        items = discovery.build_hot_items(positions, views, profiles, quotes, today, 10)
        self.assertEqual([row["security_id"] for row in items],
                         ["SH:600000", "SZ:000001", "SH:601899"])
        self.assertEqual(items[0]["name"], "浦发银行")
        self.assertEqual(items[0]["latest_close"], 10.02)
        self.assertEqual(items[2]["models"], ["realtime"])
        self.assertEqual(len(discovery.build_hot_items(positions, views, profiles, quotes, today, 2)), 2)

    def test_ties_are_stable_by_security_id(self):
        today = date(2026, 11, 8)
        positions = [
            {"_id": "SH:600002", "count": 1, "last_at": None, "models": []},
            {"_id": "SH:600001", "count": 1, "last_at": None, "models": []},
        ]
        items = discovery.build_hot_items(positions, [], {}, {}, today, 10)
        self.assertEqual([row["security_id"] for row in items], ["SH:600001", "SH:600002"])


class ClockTests(unittest.TestCase):
    def test_view_day_uses_shanghai_time(self):
        utc = datetime(2026, 11, 7, 17, 30, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(discovery.view_day(utc), "2026-11-08")


if __name__ == "__main__":
    unittest.main()
