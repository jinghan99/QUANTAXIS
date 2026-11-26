"""Bounded security-view history and hot-security ranking for VPA navigation.

Writes only the dedicated ``vpa_security_views`` collection; market data stays
read-only. Ranking is a transparent navigation heuristic, not a recommendation.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import log1p
import re
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
ENVIRONMENT = "dev"
TIMEOUT_MS = 15000
IDENTITY = re.compile(r"^(SH|SZ|BJ):[0-9]{6}$")
POSITION_KINDS = ("position_open", "position_close")


class DiscoveryError(ValueError):
    """Explicit input error for view tracking and the hot-security query."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def view_day(moment: datetime | None = None) -> str:
    return (moment or datetime.now(SHANGHAI)).astimezone(SHANGHAI).date().isoformat()


def _activity_day(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def score_security(position_count: int, view_count: int,
                   last_activity_at: str | None, today: date) -> float:
    """Transparent score: activity volume plus a bounded recency bonus."""
    score = 3.0 * log1p(max(int(position_count), 0)) + log1p(max(int(view_count), 0))
    day = _activity_day(last_activity_at)
    if day is not None:
        age = (today - day).days
        if 0 <= age <= 7:
            score += 2.0
        elif 0 <= age <= 30:
            score += 1.0
    return round(score, 6)


def build_hot_items(position_rows: list[dict[str, Any]], view_rows: list[dict[str, Any]],
                    profiles: dict[str, str | None],
                    quotes: dict[str, dict[str, Any]],
                    today: date, limit: int) -> list[dict[str, Any]]:
    """Merge position/view aggregates into a deterministic, bounded ranking."""
    positions = {row["_id"]: row for row in position_rows if row.get("_id")}
    views = {row["_id"]: row for row in view_rows if row.get("_id")}
    items: list[dict[str, Any]] = []
    for security_id in set(positions) | set(views):
        if not IDENTITY.fullmatch(security_id):
            continue
        position = positions.get(security_id) or {}
        view = views.get(security_id) or {}
        position_count = int(position.get("count") or 0)
        view_count = int(view.get("count") or 0)
        last_position = position.get("last_at")
        last_view = view.get("last_at")
        activity = [value for value in (last_position, last_view) if isinstance(value, str) and value]
        last_activity = max(activity) if activity else None
        quote = quotes.get(security_id) or {}
        items.append({
            "security_id": security_id,
            "name": profiles.get(security_id),
            "position_operations": position_count,
            "last_position_at": last_position,
            "views": view_count,
            "last_viewed_at": last_view,
            "last_activity_at": last_activity,
            "models": sorted(value for value in (position.get("models") or []) if value),
            "latest_date": quote.get("date"),
            "latest_close": quote.get("close"),
            "score": score_security(position_count, view_count, last_activity, today),
        })
    items.sort(key=lambda row: row["security_id"])
    items.sort(key=lambda row: (row["score"], row["last_activity_at"] or ""), reverse=True)
    return items[:limit]


class DiscoveryRepository:
    """Persistence for explicit view receipts plus read-only hot aggregation."""

    def __init__(self, database: Any):
        if database.name != "quantaxis":
            raise ValueError("configured quantaxis database required")
        self.db = database

    def initialize(self) -> None:
        """Explicit DDL, called by the strategy mount during backend startup."""
        views = self.db.vpa_security_views
        views.create_index([("environment", 1), ("security_id", 1), ("view_date", 1)], unique=True)
        views.create_index([("environment", 1), ("view_date", -1)])

    def record_view(self, security_id: Any, moment: datetime | None = None) -> dict[str, Any]:
        if not isinstance(security_id, str) or not IDENTITY.fullmatch(security_id):
            raise DiscoveryError("security_id must be SH|SZ|BJ:NNNNNN.")
        market, code = security_id.split(":")
        known = self.db.stock_list.find_one(
            {"market": market, "code": code}, {"_id": 0, "code": 1}, max_time_ms=TIMEOUT_MS)
        if known is None:
            raise DiscoveryError("security_id is not present in the verified stock list.")
        day = view_day(moment)
        stamp = utc_now()
        key = {"environment": ENVIRONMENT, "security_id": security_id, "view_date": day}
        self.db.vpa_security_views.update_one(
            key,
            {"$inc": {"view_count": 1},
             "$set": {"last_viewed_at": stamp, "source": "vpa_chart"},
             "$setOnInsert": {"first_viewed_at": stamp}},
            upsert=True)
        stored = self.db.vpa_security_views.find_one(key, {"_id": 0}, max_time_ms=TIMEOUT_MS)
        if stored is None or int(stored.get("view_count") or 0) < 1:
            raise RuntimeError("view receipt write/readback mismatch")
        return {"status": "completed", "security_id": security_id, "view_date": day,
                "view_count": int(stored.get("view_count") or 0),
                "last_viewed_at": stored.get("last_viewed_at")}

    def hot_securities(self, limit: int = 10, window_days: int = 90,
                       moment: datetime | None = None) -> dict[str, Any]:
        try:
            limit, window_days = int(limit), int(window_days)
        except (TypeError, ValueError) as exc:
            raise DiscoveryError("limit and window_days must be integers.") from exc
        if not 1 <= limit <= 30:
            raise DiscoveryError("limit must be 1..30.")
        if not 7 <= window_days <= 365:
            raise DiscoveryError("window_days must be 7..365.")
        today = (moment or datetime.now(SHANGHAI)).astimezone(SHANGHAI).date()
        since = (today - timedelta(days=window_days)).isoformat()
        position_rows = list(self.db.account_operations.aggregate([
            {"$match": {"environment": ENVIRONMENT, "security_id": {"$type": "string"},
                        "kind": {"$in": list(POSITION_KINDS)},
                        "created_at": {"$gte": since}}},
            {"$group": {"_id": "$security_id", "count": {"$sum": 1},
                        "last_at": {"$max": "$created_at"},
                        "models": {"$addToSet": "$model"}}},
            {"$limit": 500},
        ], maxTimeMS=TIMEOUT_MS))
        view_rows = list(self.db.vpa_security_views.aggregate([
            {"$match": {"environment": ENVIRONMENT, "view_date": {"$gte": since}}},
            {"$group": {"_id": "$security_id", "count": {"$sum": "$view_count"},
                        "last_at": {"$max": "$last_viewed_at"}}},
            {"$limit": 500},
        ], maxTimeMS=TIMEOUT_MS))
        ids = sorted({row["_id"] for row in position_rows + view_rows
                      if isinstance(row.get("_id"), str) and IDENTITY.fullmatch(row["_id"])})
        profiles: dict[str, str | None] = {}
        if ids:
            for row in self.db.stock_list.find(
                    {"security_id": {"$in": ids}},
                    {"_id": 0, "security_id": 1, "name": 1}, max_time_ms=TIMEOUT_MS):
                profiles[row["security_id"]] = row.get("name")
        ranked = build_hot_items(position_rows, view_rows, profiles, {}, today, limit)
        quotes: dict[str, dict[str, Any]] = {}
        for item in ranked:
            market, code = item["security_id"].split(":")
            row = next(self.db.stock_day.find(
                {"market": market, "code": code}, {"_id": 0, "date": 1, "close": 1}
            ).sort("date", -1).limit(1).max_time_ms(TIMEOUT_MS), None)
            if row:
                quotes[item["security_id"]] = {"date": row.get("date"), "close": row.get("close")}
        items = build_hot_items(position_rows, view_rows, profiles, quotes, today, limit)
        return {
            "status": "available" if items else "unavailable",
            "items": items,
            "limit": limit,
            "window_days": window_days,
            "environment": ENVIRONMENT,
            "as_of": today.isoformat(),
            "methodology": [
                f"持仓操作 = account_operations 中近 {window_days} 天 position_open/position_close 条数（仅 environment=dev 且有 security_id 的记录）",
                f"查看次数 = vpa_security_views 近 {window_days} 天按日累加（仅 environment=dev）",
                "分数 = 3×ln(1+持仓操作) + ln(1+查看次数) + 近 7 日 +2 / 近 30 日 +1；同分按最近活动时间、再按代码排序",
                "热门列表是研究快捷入口，不是选股推荐",
            ],
            "unavailable": [
                {"field": "industry", "label": "行业", "reason": "当前未采集行业归属"},
                {"field": "float_shares", "label": "流通股本", "reason": "当前未采集流通股本口径"},
            ],
        }
