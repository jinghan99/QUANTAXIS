"""Explicit Mongo write/readback for the complete A-share trading calendar."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from pymongo import UpdateOne

from QUANTAXIS.QAFetch.trading_calendar_refresh import build_snapshot

DAY_COLLECTION = "trading_calendar_days"
SNAPSHOT_COLLECTION = "trading_calendar_snapshots"
MARKETS = ("SH", "SZ", "BJ")
MARKET_LAUNCH = {"BJ": date(2021, 11, 15)}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TradingCalendarRepository:
    """Write the full migrated calendar and read it back exactly.

    The analysis path never calls this repository; it only reads through
    ``QAFetch.trading_calendar.MongoTradingCalendar``. This class is used by the explicit
    refresh CLI after all years validate.
    """

    def __init__(self, database: Any, *, environment: str = "dev"):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError("explicit calendar environment required")
        self.db = database
        self.environment = environment

    def initialize(self) -> None:
        days = self.db[DAY_COLLECTION]
        days.create_index([("environment", 1), ("market", 1), ("date", 1)], unique=True)
        days.create_index([("market", 1), ("date", 1)])
        snapshots = self.db[SNAPSHOT_COLLECTION]
        snapshots.create_index([("environment", 1), ("year", 1)], unique=True)
        snapshots.create_index([("environment", 1), ("markets", 1), ("year", 1)])

    def save_trade_dates(self, trade_dates: Iterable[str], *, source_kind: str,
                         retrieved_at: datetime | None = None) -> dict[str, Any]:
        dates = sorted({str(value)[:10] for value in trade_dates})
        if not dates:
            raise ValueError("nonempty migrated trading dates required")
        for value in dates:
            date.fromisoformat(value)
        years = sorted({int(value[:4]) for value in dates})
        stamp = retrieved_at or datetime.now(timezone.utc)
        dates_by_market = {
            market: [value for value in dates
                     if market not in MARKET_LAUNCH
                     or date.fromisoformat(value) >= MARKET_LAUNCH[market]]
            for market in MARKETS
        }
        snapshots = [build_snapshot(year, dates, source_kind=source_kind,
                                    retrieved_at=stamp) for year in years]
        for snapshot in snapshots:
            year = int(snapshot["year"])
            snapshot["markets"] = list(MARKETS)
            snapshot["market_ranges"] = self._market_ranges(year, dates_by_market)
        self.initialize()
        day_ops = []
        for market in MARKETS:
            for value in dates_by_market[market]:
                day_ops.append(UpdateOne(
                    {"environment": self.environment, "market": market, "date": value},
                    {"$set": {"environment": self.environment, "market": market,
                              "date": value, "year": int(value[:4]), "is_trading_day": True,
                              "source_kind": source_kind, "retrieved_at": stamp.isoformat()}},
                    upsert=True))
                if len(day_ops) >= 2000:
                    self.db[DAY_COLLECTION].bulk_write(day_ops, ordered=False)
                    day_ops = []
        if day_ops:
            self.db[DAY_COLLECTION].bulk_write(day_ops, ordered=False)

        snapshot_ops = []
        for snapshot in snapshots:
            payload = dict(snapshot, environment=self.environment, updated_at=utc_now())
            payload["_id"] = f"{self.environment}:{snapshot['year']}"
            snapshot_ops.append(UpdateOne(
                {"environment": self.environment, "year": snapshot["year"]},
                {"$set": payload}, upsert=True))
        if snapshot_ops:
            self.db[SNAPSHOT_COLLECTION].bulk_write(snapshot_ops, ordered=False)

        # Remove dates/years no longer present in this full migration so stale
        # trading days cannot survive a corrected source.
        current_years = set(years)
        for row in list(self.db[SNAPSHOT_COLLECTION].find(
                {"environment": self.environment}, {"year": 1})):
            if int(row["year"]) not in current_years:
                self.db[SNAPSHOT_COLLECTION].delete_one({"_id": row["_id"]})
        for market in MARKETS:
            for year in years:
                year_dates = [value for value in dates_by_market[market]
                              if value.startswith(f"{year}-")]
                self.db[DAY_COLLECTION].delete_many({
                    "environment": self.environment, "market": market,
                    "$and": [{"date": {"$gte": f"{year}-01-01", "$lte": f"{year}-12-31"}},
                             {"date": {"$nin": year_dates}}],
                })
        return self._verify(dates_by_market, snapshots, source_kind)

    def upsert_incremental(self, trade_dates: Iterable[str], *, source_kind: str,
                           retrieved_at: datetime | None = None,
                           overlap_days: int = 45) -> dict[str, Any]:
        """Daily job: upsert only recent dates, rebuild affected year metadata.

        The overlap window absorbs source corrections around the latest date.
        It never deletes history; stale-date cleanup belongs to the explicit
        full migration, not the daily job.
        """
        dates = sorted({str(value)[:10] for value in trade_dates})
        if not dates:
            raise ValueError("nonempty migrated trading dates required")
        if not 1 <= overlap_days <= 366:
            raise ValueError("overlap_days=1..366 required")
        self.initialize()
        latest = self.db[DAY_COLLECTION].find_one(
            {"environment": self.environment, "market": "SH"}, {"date": 1},
            sort=[("date", -1)], max_time_ms=15000)
        if latest is None:
            return dict(self.save_trade_dates(dates, source_kind=source_kind,
                                              retrieved_at=retrieved_at),
                        mode="initial_full")
        cutoff = date.fromisoformat(latest["date"]) - timedelta(days=overlap_days)
        incoming = [value for value in dates if date.fromisoformat(value) >= cutoff]
        if not incoming:
            return {"status": "completed", "mode": "incremental", "source_kind": source_kind,
                    "inserted_or_updated": 0, "affected_years": [],
                    "max_date": latest["date"], "readback_verified": True}
        stamp = retrieved_at or datetime.now(timezone.utc)
        incoming_by_market = {
            market: [value for value in incoming
                     if market not in MARKET_LAUNCH
                     or date.fromisoformat(value) >= MARKET_LAUNCH[market]]
            for market in MARKETS
        }
        operations = [UpdateOne(
            {"environment": self.environment, "market": market, "date": value},
            {"$set": {"environment": self.environment, "market": market, "date": value,
                      "year": int(value[:4]), "is_trading_day": True,
                      "source_kind": source_kind, "retrieved_at": stamp.isoformat()}},
            upsert=True) for market in MARKETS for value in incoming_by_market[market]]
        if operations:
            self.db[DAY_COLLECTION].bulk_write(operations, ordered=False)
        affected_years = sorted({int(value[:4]) for value in incoming})
        snapshots = []
        for year in affected_years:
            year_dates = [row["date"] for row in self.db[DAY_COLLECTION].find(
                {"environment": self.environment, "market": "SH",
                 "date": {"$gte": f"{year}-01-01", "$lte": f"{year}-12-31"}},
                {"_id": 0, "date": 1}).sort("date", 1).max_time_ms(15000)]
            snapshot = build_snapshot(year, year_dates, source_kind=source_kind,
                                      retrieved_at=stamp)
            snapshot["markets"] = list(MARKETS)
            full_year = {
                market: [row["date"] for row in self.db[DAY_COLLECTION].find(
                    {"environment": self.environment, "market": market,
                     "date": {"$gte": f"{year}-01-01", "$lte": f"{year}-12-31"}},
                    {"_id": 0, "date": 1}).sort("date", 1).max_time_ms(15000)]
                for market in MARKETS
            }
            snapshot["market_ranges"] = self._market_ranges(year, full_year)
            payload = dict(snapshot, environment=self.environment, updated_at=utc_now(),
                           _id=f"{self.environment}:{year}")
            snapshots.append(payload)
            self.db[SNAPSHOT_COLLECTION].update_one(
                {"environment": self.environment, "year": year},
                {"$set": payload}, upsert=True)
        counts = {market: self.db[DAY_COLLECTION].count_documents(
            {"environment": self.environment, "market": market}, maxTimeMS=15000)
            for market in MARKETS}
        if counts["SH"] != counts["SZ"]:
            raise RuntimeError(f"calendar SH/SZ count mismatch after incremental refresh: {counts}")
        return {"status": "completed", "mode": "incremental", "source_kind": source_kind,
                "inserted_or_updated": len(incoming), "affected_years": affected_years,
                "max_date": incoming[-1], "trading_days": counts["SH"],
                "markets": counts, "readback_verified": True}

    @staticmethod
    def _market_ranges(year: int, dates_by_market: dict[str, list[str]]) -> dict[str, Any]:
        ranges = {}
        for market, values in dates_by_market.items():
            year_values = [value for value in values if value.startswith(f"{year}-")]
            if year_values:
                ranges[market] = {"min_date": year_values[0], "max_date": year_values[-1],
                                  "count": len(year_values)}
        return ranges

    def _verify(self, dates_by_market: dict[str, list[str]],
                snapshots: list[dict[str, Any]], source_kind: str) -> dict[str, Any]:
        summary = {}
        for market in MARKETS:
            expected = dates_by_market[market]
            count = self.db[DAY_COLLECTION].count_documents(
                {"environment": self.environment, "market": market}, maxTimeMS=15000)
            if count != len(expected):
                raise RuntimeError(f"{market} calendar readback count {count} != {len(expected)}")
            first = self.db[DAY_COLLECTION].find_one(
                {"environment": self.environment, "market": market}, {"date": 1},
                sort=[("date", 1)], max_time_ms=15000)
            last = self.db[DAY_COLLECTION].find_one(
                {"environment": self.environment, "market": market}, {"date": 1},
                sort=[("date", -1)], max_time_ms=15000)
            if expected and (not first or not last
                             or first["date"] != expected[0] or last["date"] != expected[-1]):
                raise RuntimeError(f"{market} calendar readback coverage mismatch")
            summary[market] = {"count": count,
                               "min_date": first["date"] if first else None,
                               "max_date": last["date"] if last else None}
        stored_hashes = {
            int(row["year"]): row["content_hash"] for row in self.db[SNAPSHOT_COLLECTION].find(
                {"environment": self.environment}, {"year": 1, "content_hash": 1})
        }
        expected_hashes = {int(row["year"]): row["content_hash"] for row in snapshots}
        if stored_hashes != expected_hashes:
            raise RuntimeError("calendar snapshot readback hash mismatch")
        sh_dates = dates_by_market["SH"]
        return {"status": "completed", "source_kind": source_kind,
                "environment": self.environment, "years": sorted(expected_hashes),
                "trading_days": len(sh_dates), "markets": summary,
                "min_date": sh_dates[0], "max_date": sh_dates[-1],
                "readback_verified": True}
