"""Repository tests for trend scores using mongomock (no real database)."""
import unittest

import mongomock

mongomock.SERVER_VERSION = '5.0.5'

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QASU.trend.repository import TrendScoreRepository


def score_row(security_id: str, rank: int, score: float,
              strong: bool = False, board: str = "sh") -> dict:
    return {
        "security_id": security_id,
        "market": security_id.split(":")[0],
        "code": security_id.split(":")[1],
        "name": security_id,
        "board": board,
        "rank": rank,
        "trend_score": score,
        "raw_score": score,
        "ema3_score": score,
        "strong": strong,
        "in_strong_list": strong,
        "strong_entry": strong,
        "r2": 0.8,
        "slope_annual": 0.2,
        "er": 0.3,
        "f1": 0.2,
        "f2": 0.3,
        "f3": 1.0,
        "ma_score": 1.0,
        "close": 10.0,
        "amount20": 100_000_000.0,
        "tags": [],
    }


class TrendRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient().quantaxis
        self.repo = TrendScoreRepository(self.db, environment="dev")
        self.repo.initialize()

    def test_upsert_is_idempotent_and_run_is_readable(self):
        run_id = self.repo.write_run_start("2026-11-25", "long_60", "main",
                                           {"params_version": "trend_v1"})
        written = self.repo.write_scores(
            [score_row("SH:600001", 1, 80.0, True),
             score_row("SH:600002", 2, 70.0)],
            "2026-11-25", "long_60", "main", run_id)
        self.assertEqual(written, 2)
        self.repo.write_run_finish(run_id, "completed", {
            "stock_list_count": 2, "eligible_count": 2, "scored_count": 2,
            "excluded_counts": {}, "history": {},
        })
        run = self.repo.latest_run("long_60", "main")
        self.assertEqual(run["as_of_date"], "2026-11-25")
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["scored_count"], 2)

        second = self.repo.write_run_start("2026-11-25", "long_60", "main",
                                            {"params_version": "trend_v1"})
        self.repo.write_scores(
            [score_row("SH:600001", 1, 90.0, True)],
            "2026-11-25", "long_60", "main", second)
        self.assertEqual(self.db.trend_daily_scores.count_documents({}), 1)
        rows, _ = self.repo.ranking(self.repo.latest_run("long_60", "main"))
        self.assertEqual(rows[0]["trend_score"], 90.0)

    def test_pools_and_board_kinds_are_isolated(self):
        for board_kind, pool, security in (
                ("long_60", "main", "SH:600001"),
                ("long_60", "bj", "BJ:920001"),
                ("launch_20", "main", "SH:600002")):
            run_id = self.repo.write_run_start("2026-11-25", board_kind, pool, {})
            self.repo.write_scores([score_row(security, 1, 75.0)],
                                   "2026-11-25", board_kind, pool, run_id)
            self.repo.write_run_finish(run_id, "completed", {
                "stock_list_count": 1, "eligible_count": 1, "scored_count": 1,
                "excluded_counts": {}, "history": {},
            })
        self.assertEqual(self.db.trend_daily_scores.count_documents({}), 3)
        self.assertEqual(
            self.repo.latest_run("long_60", "bj")["pool"], "bj")
        self.assertEqual(
            self.repo.latest_run("launch_20", "main")["board_kind"], "launch_20")

    def test_previous_run_and_scores_map(self):
        run_id = self.repo.write_run_start("2026-11-24", "long_60", "main", {})
        self.repo.write_scores([score_row("SH:600001", 1, 80.0, True)],
                               "2026-11-24", "long_60", "main", run_id)
        self.repo.write_run_finish(run_id, "completed", {
            "stock_list_count": 1, "eligible_count": 1, "scored_count": 1,
            "excluded_counts": {}, "history": {},
        })
        previous = self.repo.previous_run("long_60", "main", "2026-11-25")
        self.assertEqual(previous["as_of_date"], "2026-11-24")
        scores = self.repo.scores_map(previous)
        self.assertTrue(scores["SH:600001"]["in_strong_list"])

    def test_ranking_filters_board_score_and_strong(self):
        run_id = self.repo.write_run_start("2026-11-25", "long_60", "main", {})
        self.repo.write_scores([
            score_row("SH:600001", 1, 80.0, True, "sh"),
            score_row("SZ:300001", 2, 70.0, False, "cyb"),
            score_row("SH:600002", 3, 60.0, False, "sh"),
        ], "2026-11-25", "long_60", "main", run_id)
        self.repo.write_run_finish(run_id, "completed", {
            "stock_list_count": 3, "eligible_count": 3, "scored_count": 3,
            "excluded_counts": {}, "history": {},
        })
        run = self.repo.latest_run("long_60", "main")
        rows, total = self.repo.ranking(run, board="sh", min_score=65)
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["security_id"], "SH:600001")
        rows, total = self.repo.ranking(run, strong_only=True)
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["security_id"], "SH:600001")

    def test_latest_run_ignores_failed_runs(self):
        failed = self.repo.write_run_start("2026-11-25", "long_60", "main", {})
        self.repo.write_run_finish(failed, "failed", {}, error="boom")
        self.assertIsNone(self.repo.latest_run("long_60", "main"))
        completed = self.repo.write_run_start("2026-11-24", "long_60", "main", {})
        self.repo.write_run_finish(completed, "completed", {})
        self.assertEqual(self.repo.latest_run("long_60", "main")["as_of_date"],
                         "2026-11-24")


if __name__ == "__main__":
    unittest.main()
