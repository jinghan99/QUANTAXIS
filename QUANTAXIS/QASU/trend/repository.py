"""Persistence and readback for the trend ranking boards.

Writes are limited to ``trend_daily_scores`` and ``trend_daily_runs``; market
collections are read-only. Index creation is explicit through ``initialize()``
and is never performed at import time.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING, UpdateOne

SCORE_KEY = ("environment", "as_of_date", "board_kind", "pool", "security_id")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TrendScoreRepository:
    def __init__(self, database, environment: str | None = None):
        self.db = database
        from QUANTAXIS.QAUtil.runtime_env import resolve_environment

        self.environment = resolve_environment(environment)
        self.scores = database.trend_daily_scores
        self.runs = database.trend_daily_runs

    def initialize(self) -> None:
        self.scores.create_index(
            [(field, ASCENDING) for field in SCORE_KEY], unique=True)
        self.scores.create_index([
            ("environment", ASCENDING), ("as_of_date", ASCENDING),
            ("board_kind", ASCENDING), ("pool", ASCENDING),
            ("rank", ASCENDING),
        ])
        self.runs.create_index([
            ("environment", ASCENDING), ("board_kind", ASCENDING),
            ("pool", ASCENDING), ("as_of_date", DESCENDING),
        ])

    def active_run(self, board_kind: str, pool: str,
                   cutoff: str | None = None) -> dict | None:
        cutoff = cutoff or self._cutoff(30)
        return self.runs.find_one(
            {"environment": self.environment, "board_kind": board_kind,
             "pool": pool, "status": "running",
             "started_at": {"$gte": cutoff}},
            {"_id": 0, "run_id": 1, "started_at": 1},
            max_time_ms=15000,
        )

    def expire_stale_runs(self, cutoff: str | None = None) -> int:
        cutoff = cutoff or self._cutoff(30)
        result = self.runs.update_many(
            {"environment": self.environment, "status": "running",
             "started_at": {"$lt": cutoff}},
            {"$set": {"status": "failed", "finished_at": now_iso(),
                      "error": "stale running run expired"}},
        )
        return int(result.modified_count)

    @staticmethod
    def _cutoff(minutes: int) -> str:
        from datetime import timedelta
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    def write_run_start(self, as_of: str, board_kind: str, pool: str,
                        params: dict) -> str:
        run_id = "trend_" + uuid4().hex
        document = {
            "_id": run_id,
            "run_id": run_id,
            "environment": self.environment,
            "as_of_date": as_of,
            "board_kind": board_kind,
            "pool": pool,
            "status": "running",
            "started_at": now_iso(),
            "snapshot_id": params.get("snapshot_id"),
            "params_version": params.get("params_version"),
            "params_hash": params.get("params_hash"),
            "params": params,
        }
        self.runs.replace_one({"_id": run_id}, document, upsert=True)
        return run_id

    def write_run_finish(self, run_id: str, status: str, summary: dict,
                         error: str | None = None) -> None:
        update = {"status": status, "finished_at": now_iso(), **summary}
        if error:
            update["error"] = error
        self.runs.update_one({"_id": run_id}, {"$set": update})

    def write_scores(self, rows: Iterable[dict], as_of: str, board_kind: str,
                     pool: str, run_id: str) -> int:
        documents = []
        computed_at = now_iso()
        for row in rows:
            document = dict(row)
            document.update({
                "environment": self.environment,
                "as_of_date": as_of,
                "board_kind": board_kind,
                "pool": pool,
                "run_id": run_id,
                "computed_at": computed_at,
            })
            documents.append(document)
        if not documents:
            return 0
        operations = []
        for document in documents:
            key = {field: document[field] for field in SCORE_KEY}
            operations.append(UpdateOne(key, {"$set": document}, upsert=True))
        try:
            self.scores.bulk_write(operations, ordered=False)
        except TypeError:
            # mongomock (used by the contract tests) does not implement the
            # ``sort`` keyword that newer PyMongo forwards to bulk updates.
            for document in documents:
                key = {field: document[field] for field in SCORE_KEY}
                self.scores.update_one(key, {"$set": document}, upsert=True)
        self.scores.delete_many({
            "environment": self.environment,
            "as_of_date": as_of,
            "board_kind": board_kind,
            "pool": pool,
            "run_id": {"$ne": run_id},
        })
        return len(documents)

    def latest_run(self, board_kind: str, pool: str,
                   statuses: tuple[str, ...] = ("completed", "partial")) -> dict | None:
        return self.runs.find_one(
            {"environment": self.environment, "board_kind": board_kind,
             "pool": pool, "status": {"$in": list(statuses)}},
            {"_id": 0}, sort=[("as_of_date", DESCENDING),
                              ("finished_at", DESCENDING)],
            max_time_ms=15000,
        )

    def previous_run(self, board_kind: str, pool: str,
                     before_as_of: str) -> dict | None:
        return self.runs.find_one(
            {"environment": self.environment, "board_kind": board_kind,
             "pool": pool, "status": {"$in": ["completed", "partial"]},
             "as_of_date": {"$lt": before_as_of}},
            {"_id": 0}, sort=[("as_of_date", DESCENDING)],
            max_time_ms=15000,
        )

    def scores_map(self, run: dict | None) -> dict[str, dict]:
        if not run:
            return {}
        rows = self.scores.find(
            {"environment": self.environment,
             "as_of_date": run.get("as_of_date"),
             "board_kind": run.get("board_kind"),
             "pool": run.get("pool")},
            {"_id": 0, "security_id": 1, "raw_score": 1, "ema3_score": 1,
             "in_strong_list": 1},
            max_time_ms=30000,
        )
        return {row["security_id"]: row for row in rows if row.get("security_id")}

    def ranking(self, run: dict, board: str = "all", min_score: float = 0.0,
                strong_only: bool = False, limit: int = 50,
                offset: int = 0) -> tuple[list[dict], int]:
        criteria = {
            "environment": self.environment,
            "as_of_date": run.get("as_of_date"),
            "board_kind": run.get("board_kind"),
            "pool": run.get("pool"),
            "trend_score": {"$gte": float(min_score)},
        }
        if board != "all":
            criteria["board"] = board
        if strong_only:
            criteria["strong"] = True
        total = int(self.scores.count_documents(criteria, maxTimeMS=20000))
        rows = list(self.scores.find(criteria, {"_id": 0},
                                     max_time_ms=20000)
                    .sort([("rank", ASCENDING)])
                    .skip(max(0, int(offset)))
                    .limit(max(1, int(limit))))
        return rows, total

    def latest_data_date(self) -> str | None:
        row = self.db.stock_day.find_one(
            {}, {"_id": 0, "date": 1}, sort=[("date", -1)], max_time_ms=15000)
        return row.get("date") if row else None

    def recent_runs(self, board_kind: str, pool: str, limit: int = 5) -> list[dict]:
        return list(self.runs.find(
            {"environment": self.environment, "board_kind": board_kind,
             "pool": pool},
            {"_id": 0}, max_time_ms=15000,
        ).sort("as_of_date", DESCENDING).limit(max(1, int(limit))))
