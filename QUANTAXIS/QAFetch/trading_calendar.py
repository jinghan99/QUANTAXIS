"""Mongo-backed exchange calendar reads; no JSON calendar files are used."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
TIMEOUT_MS = 15000
DAY_COLLECTION = "trading_calendar_days"
SNAPSHOT_COLLECTION = "trading_calendar_snapshots"
MARKETS = ("SH", "SZ", "BJ")
MARKET_LAUNCH = {"BJ": date(2021, 11, 15)}


class CalendarUnavailable(ValueError):
    status = "unsupported"


def _iso(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value)[:10])


class MongoTradingCalendar:
    """Read-only calendar entity backed by MongoDB.

    Required collections:
      trading_calendar_days: one document per environment/market/date.
      trading_calendar_snapshots: one document per environment/year with source
      evidence, coverage, validation and content hash.
    """

    def __init__(self, database: Any, *, environment: str = "dev",
                 timeout_ms: int = TIMEOUT_MS):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError("explicit calendar environment required")
        self.db = database
        self.environment = environment
        self.timeout_ms = timeout_ms

    @staticmethod
    def _market_range(row: dict[str, Any], market: str) -> dict[str, Any] | None:
        ranges = row.get("market_ranges") or {}
        if market in ranges:
            return ranges[market]
        # Legacy snapshots written before BJ support only have one full-year
        # range; expose it for SH/SZ but never silently reuse it for BJ.
        if market in ("SH", "SZ") and row.get("min_date"):
            return {"min_date": row["min_date"], "max_date": row["max_date"],
                    "count": int(row.get("count") or 0)}
        return None

    def _snapshots(self, market: str, start: date, end: date) -> list[dict[str, Any]]:
        if market in MARKET_LAUNCH and start < MARKET_LAUNCH[market]:
            raise CalendarUnavailable(
                f"{market} calendar starts {MARKET_LAUNCH[market].isoformat()} (exchange launch)")
        rows = list(self.db[SNAPSHOT_COLLECTION].find(
            {"environment": self.environment, "markets": market,
             "year": {"$gte": start.year, "$lte": end.year}},
            {"_id": 0}).sort("year", 1).max_time_ms(self.timeout_ms))
        by_year = {int(row["year"]): row for row in rows}
        missing = [year for year in range(start.year, end.year + 1)
                   if year not in by_year or self._market_range(by_year[year], market) is None]
        if missing:
            raise CalendarUnavailable("Mongo calendar snapshot missing for "
                                      + ",".join(map(str, missing)))
        return [by_year[year] for year in range(start.year, end.year + 1)]

    def coverage(self, market: str) -> dict[str, Any]:
        rows = list(self.db[SNAPSHOT_COLLECTION].find(
            {"environment": self.environment, "markets": market}, {"_id": 0})
            .sort("year", 1).max_time_ms(self.timeout_ms))
        ranges = [(int(row["year"]), self._market_range(row, market)) for row in rows]
        ranges = [(year, value) for year, value in ranges if value is not None]
        if not ranges:
            raise CalendarUnavailable("Mongo calendar has no coverage for this market")
        return {
            "status": "available",
            "market": market,
            "min_date": min(value["min_date"] for _, value in ranges),
            "max_date": max(value["max_date"] for _, value in ranges),
            "years": [year for year, _ in ranges],
            "trading_days": sum(int(value["count"]) for _, value in ranges),
            "source_kind": rows[-1].get("source_kind"),
            "retrieved_at": rows[-1].get("retrieved_at"),
        }

    def is_trading_day(self, market: str, day: date | str) -> bool | None:
        value = _iso(day)
        coverage = self.coverage(market)
        if not (coverage["min_date"] <= value.isoformat() <= coverage["max_date"]):
            return None
        found = self.db[DAY_COLLECTION].find_one(
            {"environment": self.environment, "market": market, "date": value.isoformat()},
            {"_id": 1}, max_time_ms=self.timeout_ms)
        return found is not None

    def trading_days(self, market: str, start: date | str, end: date | str) -> list[date]:
        start_day, end_day = _iso(start), _iso(end)
        rows = self.db[DAY_COLLECTION].find(
            {"environment": self.environment, "market": market,
             "date": {"$gte": start_day.isoformat(), "$lte": end_day.isoformat()}},
            {"_id": 0, "date": 1}).sort("date", 1).max_time_ms(self.timeout_ms)
        return [date.fromisoformat(row["date"]) for row in rows]

    def window(self, market: str, start: date, end: date) -> dict[str, Any]:
        if market not in MARKETS:
            raise CalendarUnavailable("an evidenced calendar for this market is not installed")
        start_day, end_day = _iso(start), _iso(end)
        if start_day > end_day:
            raise CalendarUnavailable("calendar start must be <= end")
        snapshots = self._snapshots(market, start_day, end_day)
        sessions = self.trading_days(market, start_day, end_day)
        sources = [dict(row, content_hash=row["content_hash"]) for row in snapshots]
        fingerprint = sha256("".join(row["content_hash"] for row in snapshots).encode()).hexdigest()
        available = []
        for row in snapshots:
            value = row.get("available_at")
            if not value:
                raise CalendarUnavailable("calendar snapshot availability missing")
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise CalendarUnavailable("calendar snapshot availability requires timezone")
            available.append(parsed)
        return {"sessions": tuple(sessions), "sources": sources, "data_version": fingerprint,
                "available_at": max(available)}


def calendar_window(market: str, start: date, end: date, source: MongoTradingCalendar) -> dict[str, Any]:
    """Compatibility entry; the caller must pass the Mongo calendar entity."""
    if not isinstance(source, MongoTradingCalendar):
        raise CalendarUnavailable("Mongo calendar source required; JSON snapshots are removed")
    return source.window(market, start, end)
