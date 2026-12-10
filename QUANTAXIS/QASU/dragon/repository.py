"""Dragon scan persistence: runs, candidates and events.

Only the three ``dragon_scan_*`` collections are touched. Market collections
(``stock_day``/``stock_block``/...) stay read-only. Every document carries an
``environment`` so dev and prod can share MongoDB without mixing results.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.errors import OperationFailure

INDEX_NOT_FOUND = 27  # MongoDB IndexNotFound：旧索引不存在时属于正常情况

__all__ = ["DragonRepository", "RUNS", "CANDIDATES", "EVENTS"]

RUNS = "dragon_scan_runs"
CANDIDATES = "dragon_scan_candidates"
EVENTS = "dragon_scan_events"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DragonRepository:
    def __init__(self, database: Any, *, environment: str,
                 timeout_ms: int = 15_000):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError("environment 必须显式提供")
        self.db = database
        self.environment = environment
        self.timeout_ms = int(timeout_ms)

    # ------------------------------------------------------------------ DDL
    def initialize(self) -> None:
        runs = self.db[RUNS]
        runs.create_index([("environment", 1), ("run_id", 1)], unique=True)
        runs.create_index([("environment", 1), ("created_at", -1)])
        runs.create_index([("environment", 1), ("status", 1)])
        candidates = self.db[CANDIDATES]
        # Earlier builds used a unique key on (environment, run_id, security_id),
        # which silently overwrote a stock that belonged to two boards. Drop the
        # obsolete index before creating the board-aware unique key.
        try:
            candidates.drop_index("environment_1_run_id_1_security_id_1")
        except OperationFailure as exc:
            if exc.code != INDEX_NOT_FOUND:
                raise
        candidates.create_index(
            [("environment", 1), ("run_id", 1), ("board_id", 1), ("security_id", 1)],
            unique=True)
        candidates.create_index(
            [("environment", 1), ("run_id", 1), ("security_id", 1)])
        candidates.create_index([("environment", 1), ("run_id", 1), ("rank", 1)])
        events = self.db[EVENTS]
        events.create_index(
            [("environment", 1), ("run_id", 1), ("event_id", 1)], unique=True)
        events.create_index(
            [("environment", 1), ("run_id", 1), ("event_date", 1)])
        events.create_index(
            [("environment", 1), ("run_id", 1), ("security_id", 1)])

    # ------------------------------------------------------------------ runs
    def create_run(self, task: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        document = dict(task)
        document.setdefault("environment", self.environment)
        document.setdefault("created_at", _now())
        try:
            self.db[RUNS].insert_one(document)
            return document, True
        except Exception as exc:  # DuplicateKeyError without importing pymongo.
            if getattr(exc, "code", None) != 11000:
                raise
            existing = self.db[RUNS].find_one(
                {"environment": self.environment, "run_id": document["run_id"]},
                {"_id": 0}, max_time_ms=self.timeout_ms)
            if existing is None:
                raise
            return existing, False

    def update_run(self, run_id: str, fields: dict[str, Any]) -> None:
        payload = dict(fields)
        payload["updated_at"] = _now()
        # 写操作不支持 max_time_ms（仅查询可用）；超时由客户端 socketTimeoutMS 约束。
        self.db[RUNS].update_one(
            {"environment": self.environment, "run_id": run_id},
            {"$set": payload})

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        row = self.db[RUNS].find_one(
            {"environment": self.environment, "run_id": run_id},
            {"_id": 0}, max_time_ms=self.timeout_ms)
        return row

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        rows = self.db[RUNS].find(
            {"environment": self.environment}, {"_id": 0},
            max_time_ms=self.timeout_ms).sort("created_at", -1).limit(limit)
        return list(rows)

    # ------------------------------------------------------------------ candidates
    def save_candidates(self, run_id: str, items: list[dict[str, Any]]) -> int:
        saved = 0
        for item in items:
            document = dict(item)
            document["environment"] = self.environment
            document["run_id"] = run_id
            document["board_id"] = str(document.get("board_id") or "")
            document["updated_at"] = _now()
            self.db[CANDIDATES].update_one(
                {"environment": self.environment, "run_id": run_id,
                 "board_id": document["board_id"],
                 "security_id": document["security_id"]},
                {"$set": document}, upsert=True)
            saved += 1
        return saved

    def candidates(self, run_id: str, limit: int = 500) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 2000))
        rows = self.db[CANDIDATES].find(
            {"environment": self.environment, "run_id": run_id}, {"_id": 0},
            max_time_ms=self.timeout_ms).sort("rank", 1).limit(limit)
        return list(rows)

    # ------------------------------------------------------------------ events
    def save_events(self, run_id: str, items: list[dict[str, Any]]) -> int:
        saved = 0
        for item in items:
            document = dict(item)
            document["environment"] = self.environment
            document["run_id"] = run_id
            document.setdefault("created_at", _now())
            self.db[EVENTS].update_one(
                {"environment": self.environment, "run_id": run_id,
                 "event_id": document["event_id"]},
                {"$set": document}, upsert=True)
            saved += 1
        return saved

    def events(self, run_id: str, limit: int = 500) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 2000))
        rows = self.db[EVENTS].find(
            {"environment": self.environment, "run_id": run_id}, {"_id": 0},
            max_time_ms=self.timeout_ms).sort("event_date", -1).limit(limit)
        return list(rows)
