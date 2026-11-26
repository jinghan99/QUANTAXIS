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
    def __init__(self, database: Any, contracts: ModuleType, maximum_bars: int = 2000,
                 calendar: Any | None = None):
        self.db = database
        self.contracts = contracts
        self.maximum_bars = maximum_bars
        if calendar is None:
            try:
                from QUANTAXIS.QAFetch.trading_calendar import MongoTradingCalendar
            except ImportError as exc:
                raise ValueError("explicit project trading-calendar source required") from exc
            calendar = MongoTradingCalendar(database)
        self.calendar = calendar

    def defaults(self) -> dict[str, Any]:
        fallback_start = date(2020, 1, 2)
        requested_end = datetime.now(SHANGHAI).date()
        try:
            _, effective_start, effective_end, _ = self._choose_snapshot(
                "SH", "600000", fallback_start, requested_end)
            start_text, end_text = effective_start.isoformat(), effective_end.isoformat()
        except (ValueError, StopIteration):
            row = next(self.db.stock_day.find({"market": "SH", "code": "600000"},
                                             {"_id": 0, "date": 1}).sort("date", -1)
                       .limit(1).max_time_ms(TIMEOUT_MS), None)
            start_text, end_text = fallback_start.isoformat(), row["date"] if row else None
        try:
            coverage = self.calendar.coverage("SH")
            years = coverage["years"]
        except (ValueError, AttributeError, StopIteration):
            years = list(range(2020, requested_end.year + 1))
        profile = self.profile("SH:600000")
        latest_raw = self._latest_raw("SH", "600000")
        return {"security_id": "SH:600000", "start_date": start_text,
                "end_date": end_text, "supported_calendar_years": years,
                "mode": "retrospective_reconstruction",
                "historical_pit_verified": False,
                "security_name": profile["name"], "latest_raw": latest_raw}

    def securities(self, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
        if not isinstance(query, str) or len(query) > 40 or not 1 <= limit <= 100:
            raise ValueError("query length <=40 and limit=1..100 required")
        selector: dict[str, Any] = {"market": {"$in": ["SH", "SZ", "BJ"]}}
        if query:
            selector["$or"] = [{key: {"$regex": re.escape(query)}} for key in ("code", "name", "security_id")]
        rows = self.db.stock_list.find(selector, {"_id": 0, "security_id": 1, "market": 1,
                                                 "code": 1, "name": 1, "source": 1})
        return list(rows.sort([("market", 1), ("code", 1)]).limit(limit).max_time_ms(TIMEOUT_MS))

    def _snapshot_coverage(self, snapshot_id: str, market: str, code: str):
        """Covered date range of one QFQ snapshot for one security (indexed prefix)."""
        first = next(self.db.stock_day_qfq.find(
            {"snapshot_id": snapshot_id, "market": market, "code": code}, {"date": 1}
        ).sort("date", 1).limit(1).max_time_ms(TIMEOUT_MS), None)
        last = next(self.db.stock_day_qfq.find(
            {"snapshot_id": snapshot_id, "market": market, "code": code}, {"date": 1}
        ).sort("date", -1).limit(1).max_time_ms(TIMEOUT_MS), None)
        if not first or not last:
            return None
        return first["date"], last["date"]

    def profile(self, security_id: str) -> dict[str, Any]:
        """Verified identity and display name from stock_list (read-only)."""
        self.contracts.validate_identity(security_id)
        market, code = security_id.split(":")
        row = self.db.stock_list.find_one(
            {"market": market, "code": code},
            {"_id": 0, "name": 1, "source": 1}, max_time_ms=TIMEOUT_MS)
        return {"security_id": security_id, "market": market, "code": code,
                "name": (row or {}).get("name"), "source": (row or {}).get("source")}

    def _latest_raw(self, market: str, code: str) -> dict[str, Any]:
        """Newest stored RAW bar, independent of the QFQ snapshot coverage."""
        rows = list(self.db.stock_day.find(
            {"market": market, "code": code}, {"_id": 0, "date": 1, "close": 1}
        ).sort("date", -1).limit(2).max_time_ms(TIMEOUT_MS))
        if not rows:
            return {"date": None, "close": None, "previous_close": None, "change_pct": None}
        latest = rows[0]
        previous = rows[1] if len(rows) > 1 else None
        close = latest.get("close")
        previous_close = previous.get("close") if previous else None
        change_pct = close / previous_close - 1 if close and previous_close else None
        return {"date": latest.get("date"), "close": close,
                "previous_close": previous_close, "change_pct": change_pct}

    def _canonical_snapshot(self, security_id: str, market: str, code: str):
        """Current canonical QFQ snapshot, if the maintenance job built one."""
        collection = getattr(self.db, "stock_day_qfq_canonical", None)
        if collection is None:
            return None
        meta = collection.find_one(
            {"environment": "dev", "security_id": security_id, "status": "completed"},
            {"_id": 0, "snapshot_id": 1, "first_date": 1, "last_date": 1},
            max_time_ms=TIMEOUT_MS)
        if not meta:
            return None
        coverage = self._snapshot_coverage(meta["snapshot_id"], market, code)
        if coverage is None:
            return None
        return {"snapshot_id": meta["snapshot_id"], "coverage": coverage}

    def _choose_snapshot(self, market: str, code: str, start: date, end: date,
                         explicit: str | None = None):
        """Pick the QFQ snapshot with the largest actual effective overlap.

        Daily collection writes per-task snapshots. A task can claim a long
        requested window while its QFQ bars only cover a short recent prefix.
        Therefore candidates are ranked by the actual coverage intersection, not
        by the task's declared dates; a full-history snapshot ending one day
        earlier must beat a short snapshot that merely touches the requested end.
        The effective window is always the intersection and is reported.
        """
        c = self.contracts
        if explicit is not None:
            coverage = self._snapshot_coverage(explicit, market, code)
            if coverage is None:
                raise c.InputUnavailable("explicit QFQ snapshot has no bars for this security")
            effective_start = max(start, iso_day(coverage[0]))
            effective_end = min(end, iso_day(coverage[1]))
            if effective_start > effective_end:
                raise c.InputUnavailable("requested window is outside the explicit QFQ snapshot coverage")
            return explicit, effective_start, effective_end, coverage
        tasks = list(self.db.market_data_tasks.find(
            {"$or": [{"parameters.period": {"$exists": False}},
                     {"parameters.period": "day"}]},
            {"_id": 1, "parameters": 1, "created_at": 1}
        ).sort("created_at", -1).limit(200).max_time_ms(TIMEOUT_MS))
        candidates = []
        for task in tasks:
            parameters = task.get("parameters") or {}
            try:
                task_start = iso_day(parameters.get("start_date"))
                task_end = iso_day(parameters.get("end_date"))
            except (TypeError, ValueError):
                continue
            overlap_start, overlap_end = max(start, task_start), min(end, task_end)
            if overlap_start > overlap_end:
                continue
            candidates.append((task_end >= end,
                               (overlap_end - overlap_start).days,
                               task.get("created_at") or "", task["_id"]))
        candidates.sort(reverse=True)
        evaluated = []
        for covers_end, _, created_at, candidate in candidates[:24]:
            coverage = self._snapshot_coverage(candidate, market, code)
            if coverage is None:
                continue
            effective_start = max(start, iso_day(coverage[0]))
            effective_end = min(end, iso_day(coverage[1]))
            if effective_start > effective_end:
                continue
            evaluated.append(((effective_end - effective_start).days,
                              effective_end, False, covers_end, created_at,
                              candidate, effective_start, effective_end, coverage))
        canonical = self._canonical_snapshot(f"{market}:{code}", market, code)
        if canonical is not None:
            coverage = canonical["coverage"]
            effective_start = max(start, iso_day(coverage[0]))
            effective_end = min(end, iso_day(coverage[1]))
            if effective_start <= effective_end:
                evaluated.append(((effective_end - effective_start).days,
                                  effective_end, True, effective_end >= end, "",
                                  canonical["snapshot_id"], effective_start, effective_end,
                                  coverage))
        if not evaluated:
            raise c.InputUnavailable(
                "no QFQ snapshot covers the requested window; run collection for this range")
        # Prefer the longest actual history; then prefer the canonical series on a
        # tie, then a snapshot reaching the requested end, then the newer task.
        _, _, _, _, _, chosen, effective_start, effective_end, coverage = max(evaluated)
        return chosen, effective_start, effective_end, coverage

    def load(self, security_id: str, start_date: str, end_date: str,
             snapshot_id: str | None = None) -> dict[str, Any]:
        c = self.contracts
        c.validate_identity(security_id)
        start, end = iso_day(start_date), iso_day(end_date)
        if start > end or end > datetime.now(SHANGHAI).date():
            raise ValueError("invalid or future date window")
        market, code = security_id.split(":")
        profile = self.profile(security_id)
        latest_raw = self._latest_raw(market, code)
        chosen, effective_start, effective_end, snapshot_coverage = self._choose_snapshot(
            market, code, start, end, snapshot_id)
        effective_start_iso, effective_end_iso = effective_start.isoformat(), effective_end.isoformat()
        coverage_status = "full" if effective_start == start and effective_end == end else "partial"
        calendar = self.calendar.window(market, effective_start, effective_end)
        selector = {"market": market, "code": code,
                    "date": {"$gte": effective_start_iso, "$lte": effective_end_iso}}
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
        calendar_coverage = raw_days == expected and qfq_days == expected
        if raw_days != qfq_days:
            raise c.InputUnavailable(f"RAW/QFQ date mismatch: raw={len(raw)} qfq={len(qfq)}")
        for key in ("source", "anchor", "algorithm", "raw_version", "actions_version"):
            if len({row.get(key) for row in qfq}) != 1 or not qfq[0].get(key):
                raise c.InputUnavailable(f"QFQ snapshot {key} missing or inconsistent")
        for row in raw + qfq:
            if (row.get("source") != qfq[0]["source"] or row.get("security_id") != security_id
                    or row.get("units") != {"price": "CNY", "vol": "100-share lots", "amount": "CNY"}):
                raise c.InputUnavailable("inconsistent source, identity or declared market units")
        actions = list(self.db.stock_xdxr.find(
            {"security_id": security_id, "date": {"$lte": effective_end_iso}},
            {"_id": 0}).limit(3001).max_time_ms(TIMEOUT_MS))
        if len(actions) > 3000:
            raise c.InputUnavailable("action history resource limit exceeded")
        changing_volume = [row["date"] for row in actions
                           if effective_start_iso <= row["date"] <= effective_end_iso
                           and any(float(row.get(key, 0) or 0) != 0 for key in ("peigu", "songzhuangu", "suogu"))]
        raw_frame = pd.DataFrame(raw).rename(columns={"vol": "volume"})
        qfq_frame = pd.DataFrame(qfq).rename(columns={"vol": "volume"})
        for frame in (raw_frame, qfq_frame):
            frame["date"] = frame["date"].map(date.fromisoformat)
        available_at = max(_instant(row["fetched_at"]) for row in raw + qfq)
        qfq_factor = qfq_frame["adj"].to_numpy(dtype=float)
        if not np.isfinite(qfq_factor).all() or (qfq_factor <= 0).any():
            raise c.InputUnavailable("invalid stored adjustment factors")
        qfq_frame["adj"] = qfq_factor / qfq_factor[-1]
        for key in ("open", "high", "low", "close"):
            qfq_frame[key] = raw_frame[key].to_numpy() * qfq_frame["adj"].to_numpy()
        raw_content_hash = digest([{key: row[key] for key in NORMALIZED_RAW} for row in raw])
        for row in qfq:
            for key in ("open", "high", "low", "close"):
                matching = raw[raw_days.index(row["date"])]
                if not np.isclose(row[key], matching[key] * row["adj"], rtol=1e-6, atol=1e-6):
                    raise c.InputUnavailable("stored QFQ/RAW factor consistency failure")
        close_time = datetime.combine(effective_end, time(15), SHANGHAI)
        complete = datetime.now(SHANGHAI) >= close_time
        evidence = lambda version: c.Evidence(qfq[0]["source"], version, effective_end, available_at)
        stock = c.StockInput(
            security_id=security_id, raw_bars=raw_frame, qfq_bars=qfq_frame,
            raw_evidence=evidence(raw_content_hash), qfq_evidence=evidence(digest(qfq)),
            actions_evidence=evidence(qfq[0]["actions_version"]),
            adjustment=c.Adjustment(qfq[0]["algorithm"] + ":prefix_reanchor", effective_end,
                                    raw_content_hash, qfq[0]["actions_version"]),
            volume_unit="100-share lots", amount_unit="CNY", price_unit="CNY",
            bars_complete=complete, calendar_coverage_verified=calendar_coverage,
            volume_comparable=not changing_volume, suspended=bool(raw_frame["volume"].iloc[-1] <= 0),
        )
        execution = self.db.vpa_reference_snapshots.find_one(
            {"kind": "execution", "security_id": security_id, "environment": "dev",
             "start_date": {"$lte": effective_start_iso}, "end_date": {"$gte": effective_end_iso}},
            {"_id": 0}, sort=[("available_at", -1)], max_time_ms=TIMEOUT_MS)
        return {"stock": stock, "calendar": calendar, "snapshot_id": chosen,
                "snapshot_kind": "canonical" if chosen == (
                    self._canonical_snapshot(security_id, market, code) or {}).get("snapshot_id") else "task",
                "stored_anchor": qfq[0]["anchor"], "available_at": available_at,
                "security_name": profile["name"], "security_source": profile["source"],
                "latest_raw": latest_raw,
                "snapshot_latest_date": snapshot_coverage[1],
                "raw_content_hash": raw_content_hash, "stored_raw_version": qfq[0]["raw_version"],
                "coverage_verified": calendar_coverage, "missing_raw": missing_raw, "missing_qfq": missing_qfq,
                "unexpected_dates": extra, "volume_comparability_events": changing_volume,
                "execution_evidence": execution, "actions": actions,
                "coverage": coverage_status,
                "requested_start": start_date, "requested_end": end_date,
                "effective_start": effective_start_iso, "effective_end": effective_end_iso,
                "snapshot_coverage": {"start": snapshot_coverage[0], "end": snapshot_coverage[1]}}

    def execution_reference(self, security_id: str, start: str, end: str) -> dict[str, Any] | None:
        return self.db.vpa_reference_snapshots.find_one(
            {"kind": "execution", "security_id": security_id, "environment": "dev",
             "start_date": {"$lte": start}, "end_date": {"$gte": end}},
            {"_id": 0}, sort=[("available_at", -1)], max_time_ms=TIMEOUT_MS)

    def load_intraday(self, security_id: str, start_date: str, end_date: str,
                      maximum_bars: int = 1200) -> dict[str, Any]:
        """Load completed 60-minute bars with daily canonical QFQ factors."""
        c = self.contracts
        c.validate_identity(security_id)
        start, end = iso_day(start_date), iso_day(end_date)
        if start > end or end > datetime.now(SHANGHAI).date():
            raise ValueError("invalid or future intraday window")
        market, code = security_id.split(":")
        projection = {"_id": 0, "datetime": 1, "date": 1, "open": 1, "high": 1,
                      "low": 1, "close": 1, "vol": 1, "amount": 1, "source": 1,
                      "fetched_at": 1, "security_id": 1, "units": 1, "trade_date": 1}
        rows = list(self.db.stock_min.find(
            {"market": market, "code": code, "type": "60min",
             "date": {"$gte": start.isoformat(), "$lte": end.isoformat()}},
            projection).sort("datetime", 1).limit(maximum_bars + 1)
            .max_time_ms(TIMEOUT_MS))
        truncated = len(rows) > maximum_bars
        if truncated:
            rows = rows[-maximum_bars:]
        if not rows:
            raise c.InputUnavailable("no stored 60-minute bars; run hourly collection first")
        if any(not row.get("datetime") or not row.get("date") for row in rows):
            raise c.InputUnavailable("intraday datetime/date missing")
        if len({row["datetime"] for row in rows}) != len(rows):
            raise c.InputUnavailable("intraday duplicate bar times")
        sources = {row.get("source") for row in rows}
        if len(sources) != 1 or not next(iter(sources)):
            raise c.InputUnavailable("intraday source missing or mixed")
        canonical = self.db.stock_day_qfq_canonical.find_one(
            {"environment": "dev", "security_id": security_id, "status": "completed"},
            {"_id": 0, "snapshot_id": 1, "first_date": 1, "last_date": 1},
            max_time_ms=TIMEOUT_MS)
        if canonical is None:
            raise c.InputUnavailable("daily canonical QFQ snapshot missing for intraday adjustment")
        daily = list(self.db.stock_day_qfq.find(
            {"snapshot_id": canonical["snapshot_id"], "market": market, "code": code,
             "date": {"$gte": start.isoformat(), "$lte": end.isoformat()}},
            {"_id": 0, "date": 1, "adj": 1}).sort("date", 1).max_time_ms(TIMEOUT_MS))
        adjustments = {row["date"]: float(row["adj"]) for row in daily}
        if not adjustments:
            raise c.InputUnavailable("daily QFQ factor window missing for intraday bars")
        bars = []
        for row in rows:
            trade_date = row["date"]
            if trade_date not in adjustments:
                raise c.InputUnavailable(f"daily QFQ factor missing for {trade_date}")
            units = row.get("units") or {}
            if units.get("price") != "CNY" or units.get("amount") != "CNY":
                raise c.InputUnavailable("intraday price/amount units must be CNY")
            volume = float(row["vol"])
            if units.get("vol") == "100-share lots":
                volume *= 100
            elif units.get("vol") != "shares":
                raise c.InputUnavailable("intraday volume unit must be shares or 100-share lots")
            bars.append({"datetime": row["datetime"], "trade_date": trade_date,
                         "open": float(row["open"]), "high": float(row["high"]),
                         "low": float(row["low"]), "close": float(row["close"]),
                         "volume": volume, "amount": float(row["amount"]),
                         "adj": adjustments[trade_date],
                         "security_id": security_id,
                         "source": row["source"],
                         "fetched_at": row.get("fetched_at")})
        frame = pd.DataFrame(bars)
        calendar = self.calendar.window(market, start, end)
        expected = [day.isoformat() for day in calendar["sessions"]]
        present = sorted(set(frame["trade_date"]))
        missing_days = sorted(set(expected) - set(present))
        bars_per_day = frame.groupby("trade_date").size().to_dict()
        incomplete_days = [day for day in present if bars_per_day.get(day, 0) < 4]
        last = bars[-1]
        last_dt = datetime.fromisoformat(str(last["datetime"]).replace(" ", "T")).replace(tzinfo=SHANGHAI)
        coverage = "full" if not missing_days and not incomplete_days else "partial"
        available = [_instant(row["fetched_at"]) for row in bars if row.get("fetched_at")]
        available_at = max(available) if available else datetime.now(SHANGHAI)
        raw_content_hash = digest([{key: row[key] for key in
                                    ("datetime", "trade_date", "open", "high", "low",
                                     "close", "volume", "amount", "security_id")}
                                   for row in bars])
        profile = self.profile(security_id)
        return {
            "timeframe": "60min", "security_id": security_id,
            "security_name": profile["name"], "security_source": profile["source"],
            "raw_bars": frame, "bars": bars, "calendar": calendar,
            "snapshot_id": f"intraday-60min-{raw_content_hash[:12]}",
            "snapshot_kind": "intraday",
            "raw_content_hash": raw_content_hash, "available_at": available_at,
            "requested_start": start_date, "requested_end": end_date,
            "effective_start": present[0], "effective_end": present[-1],
            "bar_time": str(last["datetime"]), "bar_date": last["trade_date"],
            "last_bar_time": last_dt.isoformat(),
            "coverage": coverage, "missing_days": missing_days,
            "incomplete_days": incomplete_days, "truncated": truncated,
            "price_basis": "daily_qfq_factor_applied",
            "volume_unit": "shares",
            "latest_raw": {"date": str(last["datetime"]), "close": float(last["close"]),
                           "previous_close": float(bars[-2]["close"]) if len(bars) > 1 else None,
                           "change_pct": (float(last["close"]) / float(bars[-2]["close"]) - 1)
                           if len(bars) > 1 and bars[-2]["close"] else None},
        }
