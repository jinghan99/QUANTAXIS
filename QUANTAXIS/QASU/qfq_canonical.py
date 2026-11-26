"""Canonical QFQ snapshot maintenance.

One continuous forward-adjusted series per security is rebuilt from stored RAW
bars and corporate actions. The series keeps a stable snapshot id so daily
rebuilds replace rows in place instead of accumulating task snapshots. Market
data is only written through this explicit maintenance path.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Iterable

from pymongo import UpdateOne

from QUANTAXIS.QAData.qfq import (CANONICAL_ALGORITHM, CANONICAL_COLLECTION,
                                  CANONICAL_SNAPSHOT_ID, UNITS, build_qfq_rows, digest)

LOGGER = logging.getLogger(__name__)
ENVIRONMENT = "dev"
IDENTITY = re.compile(r"^(SH|SZ|BJ):[0-9]{6}$")
TIMEOUT_MS = 60000
BATCH = 500
RAW_NORMALIZED = ("date", "open", "high", "low", "close", "vol", "amount",
                  "code", "market", "security_id", "source", "fetched_at", "units")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _content_hash(rows: list[dict[str, Any]]) -> str:
    return digest([{key: row.get(key) for key in
                    ("date", "open", "high", "low", "close", "adj",
                     "raw_version", "actions_version", "anchor", "algorithm")}
                   for row in rows])


class CanonicalQFQRepository:
    """Idempotent canonical snapshot writes plus readback verification."""

    def __init__(self, database: Any, *, environment: str = ENVIRONMENT,
                 maximum_bars: int = 4000):
        if database.name != "quantaxis":
            raise ValueError("configured quantaxis database required")
        self.db = database
        self.environment = environment
        self.maximum_bars = maximum_bars

    def initialize(self) -> None:
        meta = self.db[CANONICAL_COLLECTION]
        meta.create_index([("environment", 1), ("security_id", 1)], unique=True)
        meta.create_index([("environment", 1), ("last_date", -1)])
        meta.create_index([("environment", 1), ("status", 1), ("updated_at", -1)])

    def get(self, security_id: str) -> dict[str, Any] | None:
        return self.db[CANONICAL_COLLECTION].find_one(
            {"environment": self.environment, "security_id": security_id},
            {"_id": 0}, max_time_ms=TIMEOUT_MS)

    def sync(self, security_id: str, *, run_id: str | None = None,
             write: bool = True, force_rebuild: bool = False) -> dict[str, Any]:
        if not isinstance(security_id, str) or not IDENTITY.fullmatch(security_id):
            raise ValueError("security_id must be SH|SZ|BJ:NNNNNN.")
        market, code = security_id.split(":")
        existing = self.get(security_id)
        actions = self._read_actions(security_id)
        actions_version = digest(actions)
        latest = self._latest_raw_date(market, code)
        if latest is None:
            raise ValueError("stored RAW history is empty for this security")
        raw_count = self._raw_count(market, code, existing.get("first_date") if existing else None)
        if (existing and existing.get("status") == "completed" and not force_rebuild
                and existing.get("actions_version") == actions_version
                and existing.get("last_date") == latest
                and existing.get("row_count") == raw_count):
            return {"status": "skipped", "security_id": security_id,
                    "reason": "canonical series unchanged", "row_count": raw_count,
                    "first_date": existing.get("first_date"), "last_date": latest,
                    "snapshot_id": CANONICAL_SNAPSHOT_ID,
                    "content_hash": existing.get("content_hash")}
        if (existing and existing.get("status") == "completed" and not force_rebuild
                and existing.get("actions_version") == actions_version
                and latest > existing.get("last_date", "")):
            new_raw = self._raw_since(market, code, existing["last_date"])
            if len(new_raw) == raw_count - int(existing.get("row_count") or 0):
                return self._append(security_id, market, code, existing, new_raw,
                                    run_id, write)
        return self._rebuild(security_id, market, code, actions, run_id, write)

    def _read_actions(self, security_id: str) -> list[dict[str, Any]]:
        actions = list(self.db.stock_xdxr.find(
            {"security_id": security_id}, {"_id": 0}
        ).sort("date", 1).limit(3001).max_time_ms(TIMEOUT_MS))
        if len(actions) > 3000:
            raise ValueError("corporate-action history exceeds the resource limit")
        return actions

    def _latest_raw_date(self, market: str, code: str) -> str | None:
        row = next(self.db.stock_day.find(
            {"market": market, "code": code}, {"_id": 0, "date": 1}
        ).sort("date", -1).limit(1).max_time_ms(TIMEOUT_MS), None)
        return row["date"] if row else None

    def _raw_count(self, market: str, code: str, since: str | None = None) -> int:
        query = {"market": market, "code": code}
        if since:
            query["date"] = {"$gte": since}
        return self.db.stock_day.count_documents(query, maxTimeMS=TIMEOUT_MS)

    def _raw_since(self, market: str, code: str, last_date: str) -> list[dict[str, Any]]:
        return list(self.db.stock_day.find(
            {"market": market, "code": code, "date": {"$gt": last_date}}, {"_id": 0}
        ).sort("date", 1).limit(self.maximum_bars).max_time_ms(TIMEOUT_MS))

    def _append(self, security_id: str, market: str, code: str,
                metadata: dict[str, Any], new_raw: list[dict[str, Any]],
                run_id: str | None, write: bool) -> dict[str, Any]:
        """Append new bars when the corporate-action version is unchanged.

        Without a new adjustment event the QFQ factor after the last anchor is 1,
        so new rows use raw OHLC. Existing rows keep their anchor/version fields;
        metadata carries the current last date and a chained series hash.
        """
        if not new_raw:
            return {"status": "skipped", "security_id": security_id,
                    "reason": "no new RAW bars", "last_date": metadata.get("last_date")}
        anchor = metadata.get("anchor_date") or metadata.get("last_date")
        requested_end = metadata.get("requested_end_date") or anchor
        rows = []
        for raw in new_raw:
            row = {key: raw[key] for key in RAW_NORMALIZED if key in raw}
            row.update(snapshot_id=CANONICAL_SNAPSHOT_ID, adjustment="qfq",
                       adj=1.0, anchor=anchor, requested_end_date=requested_end,
                       algorithm=metadata["algorithm"], raw_version=metadata["raw_version"],
                       actions_version=metadata["actions_version"], units=dict(UNITS))
            row["content_hash"] = digest(row)
            rows.append(row)
        self._verify_appended(new_raw, rows)
        content_hash = digest({"base": metadata.get("content_hash"),
                               "appended": [row["content_hash"] for row in rows]})
        row_count = int(metadata.get("row_count") or 0) + len(rows)
        if not write:
            return {"status": "dry_run", "security_id": security_id, "mode": "append",
                    "appended": len(rows), "row_count": row_count,
                    "last_date": rows[-1]["date"], "snapshot_id": CANONICAL_SNAPSHOT_ID,
                    "content_hash": content_hash}
        started = utc_now()
        try:
            self._write_rows(market, code, rows, delete_stale=False)
            available = [value for value in (metadata.get("available_at"),
                                             *(row.get("fetched_at") for row in rows)) if value]
            document = {
                "last_date": rows[-1]["date"], "row_count": row_count,
                "content_hash": content_hash, "available_at": max(available) if available else started,
                "status": "completed", "run_id": run_id, "started_at": started,
                "updated_at": utc_now(), "error": None, "mode": "append",
                "appended_rows": len(rows),
            }
            self.db[CANONICAL_COLLECTION].update_one(
                {"environment": self.environment, "security_id": security_id},
                {"$set": document})
            self._verify_stored(security_id, market, code, rows, content_hash,
                                expected_count=row_count, last_date=rows[-1]["date"])
        except Exception as exc:
            self._mark_failed(security_id, market, code, run_id, exc)
            raise
        return {"status": "completed", "security_id": security_id, "mode": "append",
                "appended": len(rows), "row_count": row_count,
                "first_date": metadata.get("first_date"), "last_date": rows[-1]["date"],
                "snapshot_id": CANONICAL_SNAPSHOT_ID, "content_hash": content_hash,
                "anchor": anchor, "actions_version": metadata["actions_version"]}

    def _rebuild(self, security_id: str, market: str, code: str,
                 actions: list[dict[str, Any]], run_id: str | None,
                 write: bool) -> dict[str, Any]:
        raw = list(self.db.stock_day.find(
            {"market": market, "code": code}, {"_id": 0}
        ).sort("date", -1).limit(self.maximum_bars + 1).max_time_ms(TIMEOUT_MS))
        truncated = len(raw) > self.maximum_bars
        if truncated:
            raw = raw[:self.maximum_bars]
        raw.reverse()
        if not raw:
            raise ValueError("stored RAW history is empty for this security")
        bars = [{key: row[key] for key in RAW_NORMALIZED if key in row} for row in raw]
        rows = build_qfq_rows(bars, actions, raw[-1]["date"], CANONICAL_SNAPSHOT_ID,
                              CANONICAL_ALGORITHM, requested_end_date=raw[-1]["date"])
        self._verify_rows(raw, rows)
        content_hash = _content_hash(rows)
        if not write:
            return {"status": "dry_run", "security_id": security_id, "mode": "rebuild",
                    "row_count": len(rows), "first_date": rows[0]["date"],
                    "last_date": rows[-1]["date"], "snapshot_id": CANONICAL_SNAPSHOT_ID,
                    "content_hash": content_hash, "truncated": truncated}
        started = utc_now()
        try:
            self._write_rows(market, code, rows)
            self._write_metadata(security_id, market, code, rows, content_hash,
                                 run_id, started, truncated)
            self._verify_stored(security_id, market, code, rows, content_hash,
                                expected_count=len(rows), last_date=rows[-1]["date"])
        except Exception as exc:
            self._mark_failed(security_id, market, code, run_id, exc)
            raise
        return {"status": "completed", "security_id": security_id, "mode": "rebuild",
                "row_count": len(rows), "first_date": rows[0]["date"],
                "last_date": rows[-1]["date"], "snapshot_id": CANONICAL_SNAPSHOT_ID,
                "content_hash": content_hash, "truncated": truncated,
                "anchor": rows[0]["anchor"], "actions_version": rows[0]["actions_version"]}

    def sync_many(self, security_ids: Iterable[str], *, run_id: str | None = None,
                  write: bool = True) -> dict[str, list[dict[str, Any]]]:
        succeeded, failed = [], []
        for security_id in security_ids:
            try:
                receipt = self.sync(security_id, run_id=run_id, write=write)
                (succeeded if receipt["status"] in ("completed", "skipped", "dry_run")
                 else failed).append(receipt)
            except Exception as exc:
                failed.append({"status": "failed", "security_id": security_id,
                               "error_type": type(exc).__name__, "error": str(exc)})
        return {"succeeded": succeeded, "failed": failed}

    def _verify_rows(self, raw: list[dict[str, Any]], rows: list[dict[str, Any]]) -> None:
        if [row["date"] for row in raw] != [row["date"] for row in rows]:
            raise ValueError("canonical QFQ date set differs from stored RAW")
        by_date = {row["date"]: row for row in raw}
        for row in rows:
            source = by_date[row["date"]]
            for key in ("open", "high", "low", "close"):
                expected = float(source[key]) * float(row["adj"])
                if abs(float(row[key]) - expected) > max(1e-6, abs(expected) * 1e-9):
                    raise ValueError("canonical QFQ/RAW factor consistency failure")
        if abs(float(rows[-1]["adj"]) - 1.0) > 1e-12:
            raise ValueError("canonical anchor factor is not one")

    def _verify_appended(self, raw: list[dict[str, Any]],
                         rows: list[dict[str, Any]]) -> None:
        if len(raw) != len(rows):
            raise ValueError("appended RAW/QFQ row count mismatch")
        for source, row in zip(raw, rows):
            for key in ("open", "high", "low", "close"):
                expected = float(source[key]) * float(row["adj"])
                if abs(float(row[key]) - expected) > max(1e-6, abs(expected) * 1e-9):
                    raise ValueError("appended QFQ/RAW factor consistency failure")
        if abs(float(rows[-1]["adj"]) - 1.0) > 1e-12:
            raise ValueError("appended anchor factor is not one")

    def _write_rows(self, market: str, code: str, rows: list[dict[str, Any]],
                    *, delete_stale: bool = True) -> None:
        collection = self.db.stock_day_qfq
        for offset in range(0, len(rows), BATCH):
            operations = [
                UpdateOne({"snapshot_id": CANONICAL_SNAPSHOT_ID, "market": market,
                           "code": code, "date": row["date"]},
                          {"$set": row}, upsert=True)
                for row in rows[offset:offset + BATCH]
            ]
            try:
                collection.bulk_write(operations, ordered=False)
            except TypeError:
                # mongomock lacks the pymongo bulk builder keyword path; keep the
                # same idempotent semantics instead of skipping the test fixture.
                for operation in operations:
                    collection.update_one(operation._filter, operation._doc, upsert=True)
        if not delete_stale:
            return
        dates = [row["date"] for row in rows]
        collection.delete_many({"snapshot_id": CANONICAL_SNAPSHOT_ID, "market": market,
                                "code": code, "date": {"$nin": dates}})

    def _write_metadata(self, security_id: str, market: str, code: str,
                        rows: list[dict[str, Any]], content_hash: str,
                        run_id: str | None, started: str, truncated: bool) -> None:
        available = [row.get("fetched_at") for row in rows if row.get("fetched_at")]
        document = {
            "environment": self.environment, "security_id": security_id,
            "market": market, "code": code, "snapshot_id": CANONICAL_SNAPSHOT_ID,
            "algorithm": CANONICAL_ALGORITHM, "anchor_date": rows[0]["anchor"],
            "raw_version": rows[0]["raw_version"], "actions_version": rows[0]["actions_version"],
            "requested_end_date": rows[0].get("requested_end_date"),
            "first_date": rows[0]["date"], "last_date": rows[-1]["date"],
            "row_count": len(rows), "content_hash": content_hash,
            "available_at": max(available) if available else started,
            "status": "completed", "run_id": run_id, "started_at": started,
            "updated_at": utc_now(), "truncated": truncated, "error": None,
        }
        self.db[CANONICAL_COLLECTION].update_one(
            {"environment": self.environment, "security_id": security_id},
            {"$set": document}, upsert=True)

    def _verify_stored(self, security_id: str, market: str, code: str,
                       rows: list[dict[str, Any]], content_hash: str,
                       *, expected_count: int | None = None,
                       last_date: str | None = None) -> None:
        stored = self.get(security_id)
        expected_rows = expected_count if expected_count is not None else len(rows)
        expected_last = last_date or rows[-1]["date"]
        if stored is None or stored.get("status") != "completed":
            raise RuntimeError("canonical metadata readback missing")
        if (stored.get("row_count") != expected_rows or stored.get("last_date") != expected_last
                or stored.get("content_hash") != content_hash):
            raise RuntimeError("canonical metadata readback mismatch")
        count = self.db.stock_day_qfq.count_documents(
            {"snapshot_id": CANONICAL_SNAPSHOT_ID, "market": market, "code": code},
            maxTimeMS=TIMEOUT_MS)
        if count != expected_rows:
            raise RuntimeError(f"canonical row count {count} != expected {expected_rows}")
        last = next(self.db.stock_day_qfq.find(
            {"snapshot_id": CANONICAL_SNAPSHOT_ID, "market": market, "code": code},
            {"_id": 0, "date": 1, "adj": 1}).sort("date", -1).limit(1)
            .max_time_ms(TIMEOUT_MS), None)
        if last is None or last["date"] != expected_last or abs(float(last["adj"]) - 1) > 1e-12:
            raise RuntimeError("canonical last row/anchor readback mismatch")
        inconsistent = self.db.stock_day_qfq.find_one(
            {"snapshot_id": CANONICAL_SNAPSHOT_ID, "market": market, "code": code,
             "$or": [{"anchor": {"$ne": rows[0]["anchor"]}},
                     {"raw_version": {"$ne": rows[0]["raw_version"]}},
                     {"actions_version": {"$ne": rows[0]["actions_version"]}},
                     {"algorithm": {"$ne": rows[0]["algorithm"]}}]},
            {"_id": 1}, max_time_ms=TIMEOUT_MS)
        if inconsistent is not None:
            raise RuntimeError("canonical version fields are inconsistent")

    def _mark_failed(self, security_id: str, market: str, code: str,
                     run_id: str | None, exc: Exception) -> None:
        self.db[CANONICAL_COLLECTION].update_one(
            {"environment": self.environment, "security_id": security_id},
            {"$set": {"environment": self.environment, "security_id": security_id,
                      "market": market, "code": code, "snapshot_id": CANONICAL_SNAPSHOT_ID,
                      "status": "failed", "run_id": run_id, "updated_at": utc_now(),
                      "error": f"{type(exc).__name__}: {exc}"}},
            upsert=True)
