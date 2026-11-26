"""Persistence for daily/60-minute VPA scan runs and per-security summaries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import socket
from typing import Any

TIMEOUT_MS = 30000
ENVIRONMENT = "dev"
TERMINAL = ("completed", "partial", "failed", "cancelled")
TIMEFRAMES = ("day", "60min")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScanRepository:
    def __init__(self, database: Any, *, environment: str = ENVIRONMENT):
        if database.name != "quantaxis":
            raise ValueError("configured quantaxis database required")
        self.db = database
        self.environment = environment

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _check_timeframe(timeframe: str) -> str:
        if timeframe not in TIMEFRAMES:
            raise ValueError("timeframe must be day or 60min")
        return timeframe

    def _scans(self, timeframe: str):
        return self.db.vpa_daily_scans if timeframe == "day" else self.db.vpa_intraday_scans

    def _timeframe_query(self, timeframe: str) -> dict[str, Any]:
        # Existing daily documents predate the timeframe field.
        return {"timeframe": {"$in": [timeframe, None]}} if timeframe == "day" else {
            "timeframe": timeframe}

    def _scan_key(self, payload: dict[str, Any], timeframe: str) -> dict[str, Any]:
        key = {"environment": self.environment, "security_id": payload["security_id"],
               "as_of_date": payload["as_of_date"]}
        if timeframe == "60min":
            key["bar_time"] = payload.get("bar_time") or payload.get("bar_date")
        return key

    def initialize(self) -> None:
        runs = self.db.vpa_daily_scan_runs
        runs.create_index([("environment", 1), ("created_at", -1)])
        runs.create_index([("environment", 1), ("timeframe", 1), ("as_of_date", 1), ("status", 1)])
        scans = self.db.vpa_daily_scans
        scans.create_index([("environment", 1), ("security_id", 1), ("as_of_date", 1)],
                           unique=True)
        scans.create_index([("environment", 1), ("as_of_date", -1), ("status", 1)])
        scans.create_index([("environment", 1), ("as_of_date", -1), ("attention_score", -1)])
        intraday = self.db.vpa_intraday_scans
        intraday.create_index([("environment", 1), ("security_id", 1),
                               ("as_of_date", 1), ("bar_time", 1)], unique=True)
        intraday.create_index([("environment", 1), ("as_of_date", -1), ("status", 1)])
        intraday.create_index([("environment", 1), ("as_of_date", -1), ("attention_score", -1)])

    def start_run(self, run_id: str, as_of_date: str, total: int,
                  timeframe: str = "day", **fields: Any) -> dict[str, Any]:
        timeframe = self._check_timeframe(timeframe)
        document = {"_id": run_id, "run_id": run_id, "environment": self.environment,
                    "timeframe": timeframe, "as_of_date": as_of_date,
                    "status": "running", "phase": "scanning",
                    "total": total, "processed": 0, "succeeded": 0, "failed": 0,
                    "unavailable": 0, "created_at": utc_now(), "updated_at": utc_now()}
        document.update(fields)
        self.db.vpa_daily_scan_runs.insert_one(document)
        return self.get_run(run_id)

    def update_run(self, run_id: str, **fields: Any) -> None:
        fields["updated_at"] = utc_now()
        self.db.vpa_daily_scan_runs.update_one({"_id": run_id}, {"$set": fields})

    def finish_run(self, run_id: str, status: str, **fields: Any) -> None:
        if status not in TERMINAL:
            raise ValueError("explicit terminal status required")
        fields.update(status=status, phase="finished", finished_at=utc_now(), updated_at=utc_now())
        self.db.vpa_daily_scan_runs.update_one({"_id": run_id}, {"$set": fields})

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.vpa_daily_scan_runs.find_one(
            {"_id": run_id, "environment": self.environment}, {"_id": 0}, max_time_ms=TIMEOUT_MS)

    def recent_runs(self, limit: int = 20, timeframe: str | None = None) -> list[dict[str, Any]]:
        if not 1 <= int(limit) <= 100:
            raise ValueError("limit=1..100 required")
        query: dict[str, Any] = {"environment": self.environment}
        if timeframe is not None:
            query.update(self._timeframe_query(self._check_timeframe(timeframe)))
        return list(self.db.vpa_daily_scan_runs.find(
            query, {"_id": 0}, max_time_ms=TIMEOUT_MS
        ).sort("created_at", -1).limit(int(limit)))

    def save_scan(self, document: dict[str, Any], timeframe: str = "day") -> dict[str, Any]:
        timeframe = self._check_timeframe(timeframe)
        payload = dict(document, environment=self.environment, timeframe=timeframe,
                       updated_at=utc_now())
        payload.setdefault("created_at", utc_now())
        key = self._scan_key(payload, timeframe)
        self._scans(timeframe).update_one(key, {"$set": payload}, upsert=True)
        return {"status": payload.get("status"), "security_id": payload["security_id"],
                "as_of_date": payload["as_of_date"], "timeframe": timeframe}

    def latest_scans(self, limit: int = 100, as_of_date: str | None = None,
                     status: str | None = None, sort: str = "attention",
                     timeframe: str = "day") -> list[dict[str, Any]]:
        timeframe = self._check_timeframe(timeframe)
        if not 1 <= int(limit) <= 500:
            raise ValueError("limit=1..500 required")
        if sort not in ("attention", "code"):
            raise ValueError("sort must be attention or code")
        query: dict[str, Any] = {"environment": self.environment}
        query.update(self._timeframe_query(timeframe))
        if as_of_date:
            query["as_of_date"] = as_of_date
        elif not status:
            latest = self.latest_as_of(timeframe)
            if latest:
                query["as_of_date"] = latest
        if status:
            query["status"] = status
        ordering = ([("as_of_date", -1), ("attention_score", -1), ("security_id", 1)]
                    if sort == "attention" else [("as_of_date", -1), ("security_id", 1)])
        return list(self._scans(timeframe).find(
            query, {"_id": 0}, max_time_ms=TIMEOUT_MS
        ).sort(ordering).limit(int(limit)))

    def latest_as_of(self, timeframe: str = "day") -> str | None:
        timeframe = self._check_timeframe(timeframe)
        row = next(self._scans(timeframe).find(
            {"environment": self.environment, **self._timeframe_query(timeframe)},
            {"_id": 0, "as_of_date": 1}, max_time_ms=TIMEOUT_MS
        ).sort("as_of_date", -1).limit(1), None)
        return row["as_of_date"] if row else None

    def active_run(self, max_age_hours: int = 6,
                   timeframe: str | None = None) -> dict[str, Any] | None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        query: dict[str, Any] = {"environment": self.environment, "status": "running",
                                 "created_at": {"$gte": cutoff.isoformat()}}
        if timeframe is not None:
            query.update(self._timeframe_query(self._check_timeframe(timeframe)))
        row = self.db.vpa_daily_scan_runs.find_one(query, {"_id": 0}, max_time_ms=TIMEOUT_MS)
        if row is None:
            return None
        pid, host = row.get("owner_pid"), row.get("owner_host")
        if isinstance(pid, int) and host == socket.gethostname():
            try:
                os.kill(pid, 0)
            except OSError:
                self.finish_run(row["run_id"], "failed", phase="interrupted",
                                reasons=["previous scan process is no longer alive"])
                return None
        return row

    def scans_for(self, security_id: str, limit: int = 60,
                  timeframe: str = "day") -> list[dict[str, Any]]:
        timeframe = self._check_timeframe(timeframe)
        if not 1 <= int(limit) <= 500:
            raise ValueError("limit=1..500 required")
        return list(self._scans(timeframe).find(
            {"environment": self.environment, "security_id": security_id,
             **self._timeframe_query(timeframe)},
            {"_id": 0}, max_time_ms=TIMEOUT_MS
        ).sort("as_of_date", -1).limit(int(limit)))
