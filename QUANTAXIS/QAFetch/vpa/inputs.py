"""Bounded MongoDB reads with explicit snapshot selection and quality receipts."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from hashlib import sha256
import json
import re
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .calendar import calendar_window

SHANGHAI = ZoneInfo("Asia/Shanghai")
TIMEOUT_MS = 15000
NORMALIZED_RAW = ("open", "high", "low", "close", "vol", "amount", "code", "market",
                  "security_id", "date", "date_stamp")


def digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def iso_day(value: Any) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("YYYY-MM-DD date required")
    return date.fromisoformat(value)


def _instant(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("source available_at/fetched_at missing")
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("source available_at requires timezone")
    return result


class MongoVPAInputs:
    def __init__(self, database: Any, contracts: ModuleType, maximum_bars: int = 2000):
        self.db = database
        self.contracts = contracts
        self.maximum_bars = maximum_bars

    def defaults(self) -> dict[str, Any]:
        row = next(self.db.stock_day.find({"market": "SH", "code": "600000"},
                                         {"_id": 0, "date": 1}).sort("date", -1)
                   .limit(1).max_time_ms(TIMEOUT_MS), None)
        return {"security_id": "SH:600000", "start_date": "2026-01-05",
                "end_date": row["date"] if row else None,
                "supported_calendar_years": [2026], "mode": "retrospective_reconstruction",
                "historical_pit_verified": False}

    def securities(self, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
        if not isinstance(query, str) or len(query) > 40 or not 1 <= limit <= 100:
            raise ValueError("query length <=40 and limit=1..100 required")
        selector: dict[str, Any] = {"market": {"$in": ["SH", "SZ", "BJ"]}}
        if query:
            selector["$or"] = [{key: {"$regex": re.escape(query)}} for key in ("code", "name", "security_id")]
        rows = self.db.stock_list.find(selector, {"_id": 0, "security_id": 1, "market": 1,
                                                 "code": 1, "name": 1, "source": 1})
        return list(rows.sort([("market", 1), ("code", 1)]).limit(limit).max_time_ms(TIMEOUT_MS))

    def load(self, security_id: str, start_date: str, end_date: str,
             snapshot_id: str | None = None) -> dict[str, Any]:
        c = self.contracts
        c.validate_identity(security_id)
        start, end = iso_day(start_date), iso_day(end_date)
        if start > end or end > datetime.now(SHANGHAI).date():
            raise ValueError("invalid or future date window")
        market, code = security_id.split(":")
        calendar = calendar_window(market, start, end)
        latest = next(self.db.stock_day.find(
            {"market": market, "code": code, "date": {"$lte": end_date}},
            {"_id": 0, "task_id": 1, "date": 1}).sort("date", -1).limit(1).max_time_ms(TIMEOUT_MS), None)
        if latest is None:
            raise c.InputUnavailable("RAW daily data unavailable")
        chosen = snapshot_id if snapshot_id is not None else latest.get("task_id")
        if not isinstance(chosen, str) or not chosen or len(chosen) > 100:
            raise c.InputUnavailable("explicit QFQ snapshot identity unavailable")
        selector = {"market": market, "code": code, "date": {"$gte": start_date, "$lte": end_date}}
        raw = list(self.db.stock_day.find(selector, {"_id": 0}).sort("date", 1)
                   .limit(self.maximum_bars + 1).max_time_ms(TIMEOUT_MS))
        qfq = list(self.db.stock_day_qfq.find(dict(selector, snapshot_id=chosen), {"_id": 0})
                   .sort("date", 1).limit(self.maximum_bars + 1).max_time_ms(TIMEOUT_MS))
        if not raw or not qfq or max(len(raw), len(qfq)) > self.maximum_bars:
            raise c.InputUnavailable("RAW/QFQ snapshot empty or history resource limit exceeded")
        raw_days, qfq_days = [r["date"] for r in raw], [r["date"] for r in qfq]
        expected = [d.isoformat() for d in calendar["sessions"]]
        missing_raw = sorted(set(expected) - set(raw_days))
        missing_qfq = sorted(set(expected) - set(qfq_days))
        extra = sorted((set(raw_days) | set(qfq_days)) - set(expected))
        coverage = raw_days == expected and qfq_days == expected
        if raw_days != qfq_days:
            raise c.InputUnavailable(f"RAW/QFQ date mismatch: raw={len(raw)} qfq={len(qfq)}")
        for key in ("source", "anchor", "algorithm", "raw_version", "actions_version"):
            if len({row.get(key) for row in qfq}) != 1 or not qfq[0].get(key):
                raise c.InputUnavailable(f"QFQ snapshot {key} missing or inconsistent")
        for row in raw + qfq:
            if (row.get("source") != qfq[0]["source"] or row.get("security_id") != security_id
                    or row.get("units") != {"price": "CNY", "vol": "100-share lots", "amount": "CNY"}):
                raise c.InputUnavailable("inconsistent source, identity or declared market units")
        actions = list(self.db.stock_xdxr.find({"security_id": security_id, "date": {"$lte": end_date}},
                                              {"_id": 0}).limit(3001).max_time_ms(TIMEOUT_MS))
        if len(actions) > 3000:
            raise c.InputUnavailable("action history resource limit exceeded")
        changing_volume = [row["date"] for row in actions if start_date <= row["date"] <= end_date
                           and any(float(row.get(key, 0) or 0) != 0 for key in ("peigu", "songzhuangu", "suogu"))]
        raw_frame = pd.DataFrame(raw).rename(columns={"vol": "volume"})
        qfq_frame = pd.DataFrame(qfq).rename(columns={"vol": "volume"})
        for frame in (raw_frame, qfq_frame):
            frame["date"] = frame["date"].map(date.fromisoformat)
        available_at = max(_instant(row["fetched_at"]) for row in raw + qfq)
        qfq_factor = qfq_frame["adj"].to_numpy(dtype=float)
        if not np.isfinite(qfq_factor).all() or (qfq_factor <= 0).any():
            raise c.InputUnavailable("invalid stored adjustment factors")
        # Re-anchor the declared snapshot prefix, with the transformation recorded.
        # Historical input availability remains the real capture time, never backdated.
        qfq_frame["adj"] = qfq_factor / qfq_factor[-1]
        for key in ("open", "high", "low", "close"):
            qfq_frame[key] = raw_frame[key].to_numpy() * qfq_frame["adj"].to_numpy()
        raw_content_hash = digest([{key: row[key] for key in NORMALIZED_RAW} for row in raw])
        for row in qfq:
            for key in ("open", "high", "low", "close"):
                matching = raw[raw_days.index(row["date"])]
                if not np.isclose(row[key], matching[key] * row["adj"], rtol=1e-6, atol=1e-6):
                    raise c.InputUnavailable("stored QFQ/RAW factor consistency failure")
        close_time = datetime.combine(end, time(15), SHANGHAI)
        complete = datetime.now(SHANGHAI) >= close_time
        evidence = lambda version: c.Evidence(qfq[0]["source"], version, end, available_at)
        stock = c.StockInput(
            security_id=security_id, raw_bars=raw_frame, qfq_bars=qfq_frame,
            raw_evidence=evidence(raw_content_hash), qfq_evidence=evidence(digest(qfq)),
            actions_evidence=evidence(qfq[0]["actions_version"]),
            adjustment=c.Adjustment(qfq[0]["algorithm"] + ":prefix_reanchor", end,
                                    raw_content_hash, qfq[0]["actions_version"]),
            volume_unit="100-share lots", amount_unit="CNY", price_unit="CNY",
            bars_complete=complete, calendar_coverage_verified=coverage,
            volume_comparable=not changing_volume, suspended=bool(raw_frame["volume"].iloc[-1] <= 0),
        )
        # No inference of ST, price limits, listing exceptions, or suspended dates.
        execution = self.db.vpa_reference_snapshots.find_one(
            {"kind": "execution", "security_id": security_id, "environment": "dev",
             "start_date": {"$lte": start_date}, "end_date": {"$gte": end_date}},
            {"_id": 0}, sort=[("available_at", -1)], max_time_ms=TIMEOUT_MS)
        return {"stock": stock, "calendar": calendar, "snapshot_id": chosen,
                "stored_anchor": qfq[0]["anchor"], "available_at": available_at,
                "raw_content_hash": raw_content_hash, "stored_raw_version": qfq[0]["raw_version"],
                "coverage_verified": coverage, "missing_raw": missing_raw, "missing_qfq": missing_qfq,
                "unexpected_dates": extra, "volume_comparability_events": changing_volume,
                "execution_evidence": execution, "actions": actions}

    def execution_reference(self, security_id: str, start: str, end: str) -> dict[str, Any] | None:
        return self.db.vpa_reference_snapshots.find_one(
            {"kind": "execution", "security_id": security_id, "environment": "dev",
             "start_date": {"$lte": start}, "end_date": {"$gte": end}},
            {"_id": 0}, sort=[("available_at", -1)], max_time_ms=TIMEOUT_MS)
