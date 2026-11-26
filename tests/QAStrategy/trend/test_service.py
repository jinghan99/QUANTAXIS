"""Service orchestration tests with in-memory reader/repository fakes."""
import unittest
from datetime import date, timedelta

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAStrategy.trend.service import TrendService


def business_days(end: str, count: int) -> list[str]:
    days = []
    current = date.fromisoformat(end)
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current -= timedelta(days=1)
    return list(reversed(days))


class FakeReader:
    snapshot_id = "dev-qfq-canonical"

    def __init__(self):
        self.as_of = "2026-11-25"
        self.calendar_days = business_days(self.as_of, 140)
        self.ready = True

    def stock_total(self):
        return 4

    def stock_list(self):
        return [
            {"security_id": "SH:600000", "market": "SH", "code": "600000",
             "name": "浦发银行"},
            {"security_id": "SH:600001", "market": "SH", "code": "600001",
             "name": "测试一"},
            {"security_id": "SH:600002", "market": "SH", "code": "600002",
             "name": "测试二"},
            {"security_id": "BJ:920001", "market": "BJ", "code": "920001",
             "name": "北交测试"},
        ]

    def canonical_metadata(self):
        return {
            security_id: {"security_id": security_id,
                          "market": security_id.split(":")[0],
                          "code": security_id.split(":")[1],
                          "status": "completed",
                          "first_date": self.calendar_days[-130],
                          "last_date": self.as_of, "row_count": 1000}
            for security_id in ("SH:600000", "SH:600001", "SH:600002",
                                "BJ:920001")
        }

    def latest_as_of(self):
        return self.as_of, 1.0

    def latest_closed_day(self):
        return date.fromisoformat(self.as_of)

    def collection_ready(self, as_of):
        return {"ready": self.ready, "reason": None if self.ready else "not ready"}

    def canonical_coverage(self, as_of):
        return 4

    def calendar(self, start, end):
        return [day for day in self.calendar_days if start <= day <= end]

    def load_bars(self, securities, start, end, workers=4):
        slopes = {"SH:600000": 0.20, "SH:600001": 0.05,
                  "SH:600002": 0.01, "BJ:920001": 0.10}
        result = {}
        for stock in securities:
            security_id = stock["security_id"]
            bars = []
            for index, day in enumerate(self.calendar_days[-80:]):
                close = 10.0 + slopes[security_id] * index
                bars.append({"date": day, "close": close, "high": close + 0.2,
                             "low": close - 0.2, "vol": 1000.0,
                             "amount": 100_000_000.0})
            result[security_id] = bars
        return result

    def latest_data_date(self):
        return self.as_of


class FakeRepository:
    def __init__(self):
        self.runs = {}
        self.scores = {}
        self.sequence = 0

    def initialize(self):
        return None

    def expire_stale_runs(self):
        return 0

    def active_run(self, board_kind, pool, cutoff=None):
        return None

    def write_run_start(self, as_of, board_kind, pool, params):
        self.sequence += 1
        run_id = f"run-{self.sequence}"
        self.runs[(board_kind, pool)] = {
            "run_id": run_id, "as_of_date": as_of, "board_kind": board_kind,
            "pool": pool, "status": "running", "finished_at": None,
            "params": params, "snapshot_id": params.get("snapshot_id"),
        }
        return run_id

    def write_scores(self, rows, as_of, board_kind, pool, run_id):
        self.scores[(board_kind, pool)] = [dict(row, run_id=run_id) for row in rows]
        return len(rows)

    def write_run_finish(self, run_id, status, summary, error=None):
        for run in self.runs.values():
            if run["run_id"] == run_id:
                run.update(summary)
                run["status"] = status
                run["finished_at"] = "2026-11-25T12:00:00+00:00"
                break

    def latest_run(self, board_kind, pool, statuses=("completed", "partial")):
        run = self.runs.get((board_kind, pool))
        if run and run["status"] in statuses:
            return run
        return None

    def previous_run(self, board_kind, pool, before_as_of):
        run = self.latest_run(board_kind, pool)
        if run and run["as_of_date"] < before_as_of:
            return run
        return None

    def scores_map(self, run):
        if not run:
            return {}
        return {row["security_id"]: row
                for row in self.scores.get((run["board_kind"], run["pool"]), [])}

    def ranking(self, run, board="all", min_score=0.0, strong_only=False,
                limit=50, offset=0):
        rows = list(self.scores.get((run["board_kind"], run["pool"]), []))
        if board != "all":
            rows = [row for row in rows if row["board"] == board]
        rows = [row for row in rows if row["trend_score"] >= min_score]
        if strong_only:
            rows = [row for row in rows if row["strong"]]
        rows.sort(key=lambda row: row["rank"])
        total = len(rows)
        return rows[offset:offset + limit], total

    def latest_data_date(self):
        return "2026-11-25"


class TrendServiceTests(unittest.TestCase):
    def setUp(self):
        self.reader = FakeReader()
        self.repository = FakeRepository()
        self.service = TrendService(self.reader, self.repository,
                                    max_workers=1)

    def test_run_builds_two_boards_and_separates_bj_pool(self):
        summary = self.service.run(as_of="2026-11-25", dry_run=False)
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(len(summary["boards"]), 4)
        self.assertEqual(len(self.repository.runs), 4)
        main = self.service.ranking("long_60", board="all")
        self.assertEqual(main["ranking"]["total"], 3)
        self.assertEqual(main["ranking"]["items"][0]["security_id"], "SH:600000")
        bj = self.service.ranking("long_60", board="bj")
        self.assertEqual(bj["ranking"]["items"][0]["security_id"], "BJ:920001")
        launch = self.service.ranking("launch_20", board="all")
        self.assertEqual(launch["board_kind"], "launch_20")
        self.assertEqual(launch["universe"]["strong"], 1)

    def test_dry_run_does_not_write(self):
        summary = self.service.run(as_of="2026-11-25", dry_run=True)
        self.assertTrue(summary["dry_run"])
        self.assertEqual(self.repository.runs, {})
        self.assertEqual(self.repository.scores, {})

    def test_run_if_due_skips_when_collection_not_ready(self):
        self.reader.ready = False
        receipt = self.service.run_if_due()
        self.assertEqual(receipt["status"], "skipped")
        self.assertIn("reason", receipt)

    def test_run_if_due_skips_when_scores_already_exist(self):
        self.service.run(as_of="2026-11-25", dry_run=False)
        receipt = self.service.run_if_due()
        self.assertEqual(receipt["status"], "skipped")
        self.assertIn("already finished", receipt["reason"])


if __name__ == "__main__":
    unittest.main()
