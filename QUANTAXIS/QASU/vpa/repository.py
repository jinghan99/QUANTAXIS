"""Atomic run admission, bounded evidence writes and verified result readback."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any

from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError

TERMINAL = ("completed", "partial", "unavailable", "unsupported", "failed", "cancelled")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def content_hash(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


class RunConflict(RuntimeError):
    pass


class ResearchRepository:
    def __init__(self, database: Any):
        if database.name != "quantaxis":
            raise ValueError("configured quantaxis database required")
        self.db = database

    def initialize(self) -> None:
        """Explicit authorized DDL, called by the strategy mount during backend startup."""
        runs = self.db.vpa_research_runs
        runs.create_index("active_key", unique=True, partialFilterExpression={"active_key": {"$exists": True}})
        runs.create_index([("environment", 1), ("request_id", 1)], unique=True)
        runs.create_index([("environment", 1), ("created_at", -1)])
        self.db.vpa_research_events.create_index([("environment", 1), ("run_id", 1), ("event_id", 1)], unique=True)
        self.db.vpa_research_trades.create_index([("environment", 1), ("run_id", 1), ("seq", 1)], unique=True)
        refs = self.db.vpa_reference_snapshots
        refs.create_index([("environment", 1), ("kind", 1), ("content_hash", 1)], unique=True)
        refs.create_index([("environment", 1), ("kind", 1), ("security_id", 1), ("available_at", -1)])

    def ready(self) -> bool:
        names = set(self.db.list_collection_names(filter={"name": {"$in": ["vpa_research_runs",
                    "vpa_research_events", "vpa_research_trades", "vpa_reference_snapshots"]}}, maxTimeMS=15000))
        if len(names) != 4:
            return False
        indexes = list(self.db.vpa_research_runs.list_indexes())
        return any(row.get("unique") and "active_key" in row["key"] for row in indexes)

    def admit(self, task: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        try:
            self.db.vpa_research_runs.insert_one(dict(task, _id=task["run_id"], active_key="dev:vpa"))
            return task, True
        except DuplicateKeyError as exc:
            previous = self.db.vpa_research_runs.find_one(
                {"environment": "dev", "request_id": task["request_id"]}, {"_id": 0}, max_time_ms=15000)
            if previous is not None and previous["request_hash"] == task["request_hash"]:
                return previous, False
            raise RunConflict(
                "已有 VPA 研究任务在运行，或本次 request_id 与已有任务冲突；请等待当前任务结束后再试"
            ) from exc

    def get(self, run_id: str) -> dict[str, Any] | None:
        return self.db.vpa_research_runs.find_one({"_id": run_id, "environment": "dev"},
                                                 {"_id": 0}, max_time_ms=15000)

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("limit=1..100 required")
        return list(self.db.vpa_research_runs.find({"environment": "dev"}, {"_id": 0, "result": 0},
                                                  max_time_ms=15000).sort("created_at", -1).limit(limit))

    def update(self, run_id: str, terminal: bool = False, **fields: Any) -> None:
        update: dict[str, Any] = {"$set": dict(fields, updated_at=now())}
        if terminal:
            if fields.get("status") not in TERMINAL:
                raise ValueError("explicit terminal status required")
            update["$unset"] = {"active_key": ""}
        self.db.vpa_research_runs.update_one({"_id": run_id, "environment": "dev"}, update)

    def request_cancel(self, run_id: str) -> dict[str, Any] | None:
        self.db.vpa_research_runs.update_one(
            {"_id": run_id, "environment": "dev", "status": {"$nin": list(TERMINAL)}},
            {"$set": {"cancel_requested": True, "updated_at": now()}})
        return self.get(run_id)

    def save_reference(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("kind") not in ("calendar", "execution") or payload.get("environment") != "dev":
            raise ValueError("explicit dev calendar/execution reference required")
        normalized = dict(payload)
        if "content_hash" in normalized:
            source_hash = normalized.pop("content_hash")
            if ("source_content_hash" in normalized
                    and normalized["source_content_hash"] != source_hash):
                raise ValueError("conflicting source content hashes")
            normalized["source_content_hash"] = source_hash
        fingerprint = content_hash(normalized)
        query = {"environment": "dev", "kind": payload["kind"], "content_hash": fingerprint}
        self.db.vpa_reference_snapshots.update_one(query, {"$setOnInsert": dict(normalized,
            content_hash=fingerprint, captured_at=now())}, upsert=True)
        stored = self.db.vpa_reference_snapshots.find_one(query, {"_id": 0}, max_time_ms=15000)
        if (stored is None or stored.get("content_hash") != fingerprint
                or any(stored.get(key) != value for key, value in normalized.items())):
            raise RuntimeError("reference write/readback mismatch")
        return {"status": "completed", "content_hash": fingerprint, "readback_verified": True}

    def _save_rows(self, collection: str, run_id: str, rows: list[dict[str, Any]], key: str) -> None:
        target = self.db[collection]
        for offset in range(0, len(rows), 100):
            batch = rows[offset:offset + 100]
            operations = [UpdateOne({"environment": "dev", "run_id": run_id, key: row[key]},
                          {"$setOnInsert": dict(row, run_id=run_id, environment="dev")}, upsert=True)
                          for row in batch]
            if operations:
                target.bulk_write(operations, ordered=True)
            actual = list(target.find({"environment": "dev", "run_id": run_id,
                                      key: {"$in": [row[key] for row in batch]}},
                                     {"_id": 0}, max_time_ms=15000))
            by_key = {row[key]: row for row in actual}
            for row in batch:
                if row[key] not in by_key or any(by_key[row[key]].get(k) != v for k, v in row.items()):
                    raise RuntimeError(f"{collection}: conflicting or missing readback")

    def save_result(self, run_id: str, result: dict[str, Any]) -> None:
        events, trades = result.get("events", []), result.get("trades", [])
        summary = {key: value for key, value in result.items() if key not in ("events", "trades")}
        encoded = json.dumps(summary, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > 8 * 1024 * 1024:
            raise ValueError("research result exceeds bounded document size")
        self.update(run_id, status="saving", phase="readback", processed=len(events) + len(trades))
        self._save_rows("vpa_research_events", run_id, events, "event_id")
        self._save_rows("vpa_research_trades", run_id, trades, "seq")
        result_hash = content_hash(summary)
        self.update(run_id, result=summary, result_hash=result_hash)
        stored = self.get(run_id)
        if stored is None or content_hash(stored.get("result")) != result_hash:
            raise RuntimeError("result summary write/readback mismatch")
        self.update(run_id, terminal=True, status=result["status"], phase="finished", finished_at=now(),
                    event_count=len(events), trade_count=len(trades), readback_verified=True,
                    progress=1.0 if result["status"] in ("completed", "partial") else None)

    def rows(self, run_id: str, kind: str, offset: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        if kind not in ("events", "trades") or not 0 <= offset <= 100000 or not 1 <= limit <= 500:
            raise ValueError("bounded events/trades pagination required")
        collection = "vpa_research_" + kind
        sort_key = "event_id" if kind == "events" else "seq"
        return list(self.db[collection].find({"environment": "dev", "run_id": run_id},
                                             {"_id": 0}, max_time_ms=15000)
                    .sort(sort_key, 1).skip(offset).limit(limit))
