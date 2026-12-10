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
MAX_HISTORY = 250
MAX_HISTORY_TOP = 50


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
        # 按日查询历史推荐：候选冗余 as_of，避免每次回表 join runs。
        candidates.create_index([("environment", 1), ("as_of", 1), ("rank", 1)])
        events = self.db[EVENTS]
        events.create_index(
            [("environment", 1), ("run_id", 1), ("event_id", 1)], unique=True)
        events.create_index(
            [("environment", 1), ("run_id", 1), ("event_date", 1)])
        events.create_index(
            [("environment", 1), ("run_id", 1), ("security_id", 1)])
        events.create_index([("environment", 1), ("as_of", 1), ("event_date", 1)])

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
    def save_candidates(self, run_id: str, items: list[dict[str, Any]],
                        *, as_of: Optional[str] = None) -> int:
        saved = 0
        for item in items:
            document = dict(item)
            document["environment"] = self.environment
            document["run_id"] = run_id
            if as_of:
                document["as_of"] = str(as_of)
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

    # ------------------------------------------------------------------ history
    def history(self, limit: int = 30, *, top: int = 10) -> list[dict[str, Any]]:
        """每日推荐历史：每个交易日一条汇总 + 前 ``top`` 名候选。

        只返回已完成/部分完成的运行；同一 ``as_of`` 有多条时取最近创建的一条。
        limit 有上限，查询次数为 1 + 天数，不会按全市场展开。
        """
        limit = max(1, min(int(limit), MAX_HISTORY))
        top = max(0, min(int(top), MAX_HISTORY_TOP))
        runs = list(self.db[RUNS].find(
            {"environment": self.environment,
             "status": {"$in": ["completed", "partial"]},
             "as_of": {"$ne": None}},
            {"_id": 0, "run_id": 1, "as_of": 1, "status": 1, "candidate_count": 1,
             "event_count": 1, "filtered_count": 1, "board_basis": 1, "board_pit": 1,
             "created_at": 1},
            max_time_ms=self.timeout_ms).sort("created_at", -1).limit(limit * 3))
        seen: set[str] = set()
        days: list[dict[str, Any]] = []
        for run in runs:
            as_of = str(run.get("as_of") or "")
            if not as_of or as_of in seen:
                continue
            seen.add(as_of)
            # 当日口径取该日最新一次运行；同一证券可能属于多个板块（55 行/45 只），
            # 摘要按证券去重保留最好名次，完整板块明细由 run_id 的候选接口提供。
            raw = self.candidates_by_date(as_of, limit=max(top * 4, top), run_id=run.get("run_id"))
            items, seen_ids = [], set()
            for item in raw:
                security_id = str(item.get("security_id") or "")
                if security_id in seen_ids:
                    continue
                seen_ids.add(security_id)
                items.append(item)
                if len(items) >= top:
                    break
            days.append({
                "as_of": as_of,
                "run_id": run.get("run_id"),
                "status": run.get("status"),
                "candidate_count": run.get("candidate_count"),
                "event_count": run.get("event_count"),
                "filtered_count": run.get("filtered_count"),
                "board_basis": run.get("board_basis"),
                "board_pit": run.get("board_pit"),
                "created_at": run.get("created_at"),
                "top": items,
            })
            if len(days) >= limit:
                break
        return days

    def candidates_by_date(self, as_of: str, *, limit: int = 500,
                           run_id: Optional[str] = None) -> list[dict[str, Any]]:
        """某交易日的候选（依赖候选文档上的 as_of 字段）。

        传 ``run_id`` 时只取该次运行，这是"当日推荐"的正确口径：同一天多次扫描
        不会把同一证券重复列出。不传则返回该日全部运行并集的候选。
        """
        limit = max(1, min(int(limit), 2000))
        query: dict[str, Any] = {"environment": self.environment, "as_of": str(as_of)}
        if run_id:
            query["run_id"] = str(run_id)
        rows = self.db[CANDIDATES].find(
            query,
            {"_id": 0, "evidence": 0, "metrics": 0, "top_risk": 0, "second_wave": 0},
            max_time_ms=self.timeout_ms).sort("rank", 1).limit(limit)
        return list(rows)

    def backfill_as_of(self, *, batch: int = 200) -> dict[str, int]:
        """给历史候选/事件补 as_of（幂等）。按 run_id 从 runs 取日期。"""
        report = {"candidates": 0, "events": 0, "runs_missing": 0}
        for collection in (CANDIDATES, EVENTS):
            run_ids = self.db[collection].distinct(
                "run_id", {"environment": self.environment,
                           "as_of": {"$exists": False}})
            for index in range(0, len(run_ids), max(1, batch)):
                for run_id in run_ids[index:index + batch]:
                    run = self.db[RUNS].find_one(
                        {"environment": self.environment, "run_id": run_id},
                        {"_id": 0, "as_of": 1}, max_time_ms=self.timeout_ms)
                    as_of = (run or {}).get("as_of")
                    if not as_of:
                        report["runs_missing"] += 1
                        continue
                    result = self.db[collection].update_many(
                        {"environment": self.environment, "run_id": run_id,
                         "as_of": {"$exists": False}},
                        {"$set": {"as_of": str(as_of)}})
                    key = "candidates" if collection == CANDIDATES else "events"
                    report[key] += int(getattr(result, "modified_count", 0) or 0)
        return report

    # ------------------------------------------------------------------ events
    def save_events(self, run_id: str, items: list[dict[str, Any]],
                    *, as_of: Optional[str] = None) -> int:
        saved = 0
        for item in items:
            document = dict(item)
            document["environment"] = self.environment
            document["run_id"] = run_id
            if as_of:
                document["as_of"] = str(as_of)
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
