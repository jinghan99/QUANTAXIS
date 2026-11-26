"""Read-only Mongo inputs for the trend ranking boards.

The reader only touches canonical QFQ snapshots, the collected reference list,
the project trading calendar and task receipts. It never writes and never
substitutes RAW data when the canonical snapshot is missing.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
BAR_PROJECTION = {
    "_id": 0, "code": 1, "date": 1, "close": 1, "high": 1, "low": 1,
    "vol": 1, "amount": 1,
}
METADATA_PROJECTION = {
    "_id": 0, "security_id": 1, "market": 1, "code": 1, "status": 1,
    "first_date": 1, "last_date": 1, "row_count": 1,
}


class TrendDataUnavailable(RuntimeError):
    """The requested market input is not collected or not ready."""


def _as_float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class TrendBarReader:
    def __init__(self, database, environment: str = "dev",
                 snapshot_id: str = "dev-qfq-canonical"):
        self.db = database
        self.environment = environment
        self.snapshot_id = snapshot_id

    def stock_total(self) -> int:
        return int(self.db.stock_list.count_documents(
            {"market": {"$in": ["SH", "SZ", "BJ"]}}, maxTimeMS=15000))

    def stock_list(self) -> list[dict]:
        rows = self.db.stock_list.find(
            {"market": {"$in": ["SH", "SZ", "BJ"]}, "code": {"$exists": True}},
            {"_id": 0, "market": 1, "code": 1, "name": 1},
            max_time_ms=20000,
        ).sort([("market", 1), ("code", 1)])
        return [
            {"market": row["market"], "code": row["code"],
             "name": row.get("name") or "",
             "security_id": f"{row['market']}:{row['code']}"}
            for row in rows if row.get("market") and row.get("code")
        ]

    def canonical_metadata(self) -> dict[str, dict]:
        rows = self.db.stock_day_qfq_canonical.find(
            {"environment": self.environment},
            METADATA_PROJECTION,
            max_time_ms=20000,
        )
        return {
            row["security_id"]: row
            for row in rows if row.get("security_id")
        }

    def canonical_coverage(self, as_of: str) -> int:
        return int(self.db.stock_day_qfq_canonical.count_documents(
            {"environment": self.environment, "status": "completed",
             "last_date": {"$gte": as_of}},
            maxTimeMS=20000,
        ))

    def latest_as_of(self) -> tuple[str, float]:
        total = self.stock_total()
        if total <= 0:
            raise TrendDataUnavailable("stock_list is empty")
        threshold = max(100, int(total * 0.9))
        rows = self.db.stock_day_qfq_canonical.aggregate([
            {"$match": {"environment": self.environment, "status": "completed"}},
            {"$group": {"_id": "$last_date", "count": {"$sum": 1}}},
            {"$sort": {"_id": -1}},
        ], maxTimeMS=30000)
        for row in rows:
            day = row.get("_id")
            count = int(row.get("count") or 0)
            if day and count >= threshold:
                return str(day), round(count / total, 4)
        raise TrendDataUnavailable(
            "canonical QFQ snapshot does not cover 90% of stock_list yet")

    def latest_data_date(self) -> str | None:
        row = self.db.stock_day.find_one(
            {}, {"_id": 0, "date": 1}, sort=[("date", -1)], max_time_ms=15000)
        return row.get("date") if row else None

    def latest_closed_day(self, moment: datetime | None = None) -> date:
        current = moment or datetime.now(SHANGHAI)
        day = current.date() if current.hour >= 15 else current.date() - timedelta(days=1)
        try:
            row = self.db.trading_calendar_days.find_one(
                {"environment": self.environment, "market": "SH",
                 "date": {"$lte": day.isoformat()}},
                {"_id": 0, "date": 1},
                sort=[("date", -1)], max_time_ms=15000,
            )
            if row and row.get("date"):
                return date.fromisoformat(row["date"])
        except Exception:
            pass
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        return day

    def calendar(self, start: str, end: str) -> list[str]:
        rows = self.db.trading_calendar_days.find(
            {"environment": self.environment, "market": "SH",
             "date": {"$gte": start, "$lte": end}},
            {"_id": 0, "date": 1},
            max_time_ms=20000,
        ).sort("date", 1)
        return [row["date"] for row in rows if row.get("date")]

    def collection_ready(self, as_of: str) -> dict:
        task = next(self.db.market_data_tasks.find(
            {"parameters.period": "day", "parameters.mode": "incremental",
             "$or": [{"parameters.scope": "all"},
                     {"parameters.securities.999": {"$exists": True}}]},
            {"_id": 0, "status": 1, "parameters": 1, "finished_at": 1,
             "created_at": 1},
            max_time_ms=30000,
        ).sort("created_at", -1).limit(1), None)
        if task:
            parameters = task.get("parameters") or {}
            status = task.get("status")
            if status in ("completed", "partial"):
                if str(parameters.get("end_date") or "") < as_of:
                    return {"ready": False,
                            "reason": "最近一次全市场日线任务未覆盖最新交易日",
                            "task_status": status}
                return {"ready": True, "task_status": status,
                        "end_date": parameters.get("end_date")}
            if status in ("running", "queued", "pending", "submitted"):
                return {"ready": False, "reason": "最近一次全市场日线任务尚未结束",
                        "task_status": status}
        total = self.stock_total()
        bars = int(self.db.stock_day.count_documents(
            {"date": as_of}, maxTimeMS=20000)) if total else 0
        if total and bars / total >= 0.9:
            return {"ready": True,
                    "task_status": task.get("status") if task else "missing",
                    "end_date": as_of, "fallback": "stock_day coverage",
                    "coverage": round(bars / total, 4)}
        return {"ready": False,
                "reason": "没有终态的全市场日线任务，且当日 stock_day 覆盖不足 90%",
                "task_status": task.get("status") if task else None,
                "coverage": round(bars / total, 4) if total else 0}

    def load_bars(self, securities, start: str, end: str,
                  workers: int = 4, chunk_size: int = 200) -> dict[str, list[dict]]:
        grouped: dict[str, list[str]] = {}
        for item in securities:
            market, code = item.get("market"), item.get("code")
            if market and code:
                grouped.setdefault(market, []).append(code)
        chunks = []
        for market, codes in grouped.items():
            codes = sorted(set(codes))
            for index in range(0, len(codes), chunk_size):
                chunks.append((market, codes[index:index + chunk_size]))
        if not chunks:
            return {}

        def load(chunk):
            market, codes = chunk
            rows = self.db.stock_day_qfq.find(
                {"snapshot_id": self.snapshot_id, "market": market,
                 "code": {"$in": codes}, "date": {"$gte": start, "$lte": end}},
                BAR_PROJECTION, max_time_ms=900000,
            ).sort([("code", 1), ("date", 1)])
            result: dict[str, list[dict]] = {}
            for row in rows:
                security_id = f"{market}:{row['code']}"
                result.setdefault(security_id, []).append({
                    "date": row.get("date"),
                    "close": _as_float(row.get("close")),
                    "high": _as_float(row.get("high")),
                    "low": _as_float(row.get("low")),
                    "vol": _as_float(row.get("vol")),
                    "amount": _as_float(row.get("amount")),
                })
            return result

        merged: dict[str, list[dict]] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(int(workers), 12))) as pool:
            for part in pool.map(load, chunks):
                for security_id, bars in part.items():
                    merged.setdefault(security_id, []).extend(bars)
        return merged
