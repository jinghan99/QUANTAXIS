"""只读行情工具：证券简介、前复权/不复权日线、交易日历。

所有读取都带 ``as_of`` 上界；前复权优先使用 canonical 快照，缺失时明确
标注为非 canonical 并降级为 ``partial``，不静默换源。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..contracts import ToolContext, ToolResult, SHANGHAI, validate_security_id

TIMEOUT_MS = 15000
BAR_FIELDS = {"_id": 0, "date": 1, "open": 1, "high": 1, "low": 1,
              "close": 1, "vol": 1, "amount": 1}


class SecurityArgs(BaseModel):
    security: str = Field(description="证券代码，格式 SH:600000 / SZ:000858 / BJ:430047")


class BarsArgs(BaseModel):
    security: str = Field(description="证券代码，格式 SH:600000")
    days: int = Field(default=60, ge=5, le=250, description="返回最近多少个交易日")
    adjusted: bool = Field(default=True, description="true=前复权，false=不复权")


class CalendarArgs(BaseModel):
    days: int = Field(default=10, ge=1, le=60, description="返回多少个交易日")
    direction: Literal["future", "past"] = Field(
        default="future", description="future=as_of 之后，past=as_of 之前")


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _stock(db: Any, security_id: str) -> dict[str, Any] | None:
    return db.stock_list.find_one(
        {"security_id": security_id},
        {"_id": 0, "security_id": 1, "market": 1, "code": 1, "name": 1,
         "volunit": 1, "source": 1, "industry": 1},
        max_time_ms=TIMEOUT_MS,
    )


def _canonical(db: Any, environment: str, security_id: str) -> dict[str, Any] | None:
    return db.stock_day_qfq_canonical.find_one(
        {"environment": environment, "security_id": security_id, "status": "completed"},
        {"_id": 0, "snapshot_id": 1, "first_date": 1, "last_date": 1, "row_count": 1,
         "algorithm": 1, "status": 1},
        max_time_ms=TIMEOUT_MS,
    )


def _bars(db: Any, collection: str, security_id: str, as_of: str,
          snapshot_id: str | None, days: int) -> list[dict[str, Any]]:
    """按 ``market/code`` 查询以命中既有索引，避免全表扫描。"""
    market, code = security_id.split(":")
    selector: dict[str, Any] = {"market": market, "code": code,
                                "date": {"$lte": as_of}}
    if snapshot_id:
        selector["snapshot_id"] = snapshot_id
    rows = list(db[collection].find(selector, BAR_FIELDS, max_time_ms=TIMEOUT_MS)
                .sort("date", -1).limit(days))
    rows.reverse()
    return rows


def _latest_snapshot(db: Any, security_id: str, as_of: str) -> str | None:
    """canonical 快照没有该证券时，按任务时间倒序探测可用快照（有界）。"""
    market, code = security_id.split(":")
    tasks = db.market_data_tasks.find(
        {"$or": [{"parameters.period": {"$exists": False}},
                 {"parameters.period": "day"}]},
        {"_id": 1}, max_time_ms=TIMEOUT_MS).sort("created_at", -1).limit(48)
    for task in tasks:
        snapshot = task.get("_id")
        if not snapshot:
            continue
        row = db.stock_day_qfq.find_one(
            {"snapshot_id": snapshot, "market": market, "code": code,
             "date": {"$lte": as_of}}, {"_id": 0, "date": 1},
            sort=[("date", -1)], max_time_ms=TIMEOUT_MS)
        if row:
            return str(snapshot)
    return None


def _format(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "date": row.get("date"),
        "open": _number(row.get("open")),
        "high": _number(row.get("high")),
        "low": _number(row.get("low")),
        "close": _number(row.get("close")),
        "vol": _number(row.get("vol")),
        "amount": _number(row.get("amount")),
    } for row in rows]


def security_profile(args: SecurityArgs, context: ToolContext) -> ToolResult:
    db = context.database
    security_id = validate_security_id(args.security, required=True)
    stock = _stock(db, security_id)
    if not stock:
        return ToolResult(tool="market_security_profile", status="unavailable",
                          as_of=context.as_of, source="stock_list",
                          error="stock_list 中没有该证券，可能尚未采集")
    canonical = _canonical(db, context.environment, security_id)
    market, code = security_id.split(":")
    latest = db.stock_day.find_one(
        {"market": market, "code": code, "date": {"$lte": context.as_of}},
        {"_id": 0, "date": 1, "close": 1}, sort=[("date", -1)], max_time_ms=TIMEOUT_MS)
    previous = db.stock_day.find_one(
        {"market": market, "code": code,
         "date": {"$lt": (latest or {}).get("date", context.as_of)}},
        {"_id": 0, "date": 1, "close": 1}, sort=[("date", -1)], max_time_ms=TIMEOUT_MS)
    close = _number((latest or {}).get("close"))
    previous_close = _number((previous or {}).get("close"))
    change_pct = (close / previous_close - 1) if close and previous_close else None
    data = {
        "security_id": security_id,
        "code": stock.get("code"),
        "market": stock.get("market"),
        "name": stock.get("name") or "名称未采集",
        "industry": stock.get("industry") or "未采集",
        "volunit": stock.get("volunit"),
        "list_source": stock.get("source"),
        "latest_raw_date": (latest or {}).get("date"),
        "latest_raw_close": close,
        "change_pct": change_pct,
        "qfq_snapshot": {
            "snapshot_id": (canonical or {}).get("snapshot_id"),
            "first_date": (canonical or {}).get("first_date"),
            "last_date": (canonical or {}).get("last_date"),
            "row_count": (canonical or {}).get("row_count"),
            "status": (canonical or {}).get("status") or "unavailable",
        },
    }
    status = "ok" if canonical else "partial"
    warnings = [] if canonical else ["该证券没有可用的前复权 canonical 快照"]
    return ToolResult(tool="market_security_profile", status=status, data=data,
                      as_of=context.as_of, source="stock_list/stock_day",
                      warnings=warnings)


def bars(args: BarsArgs, context: ToolContext) -> ToolResult:
    db = context.database
    security_id = validate_security_id(args.security, required=True)
    stock = _stock(db, security_id)
    name = (stock or {}).get("name") or "名称未采集"
    warnings: list[str] = []
    status = "ok"
    if args.adjusted:
        canonical = _canonical(db, context.environment, security_id)
        rows: list[dict[str, Any]] = []
        snapshot_id = None
        snapshot_kind = "canonical"
        if canonical:
            snapshot_id = canonical.get("snapshot_id")
            rows = _bars(db, "stock_day_qfq", security_id, context.as_of, snapshot_id, args.days)
        if not rows:
            fallback = _latest_snapshot(db, security_id, context.as_of)
            if fallback and fallback != snapshot_id:
                rows = _bars(db, "stock_day_qfq", security_id, context.as_of, fallback, args.days)
                snapshot_id, snapshot_kind = fallback, "task"
                status = "partial"
                warnings.append("未找到 canonical 快照，当前使用每日采集任务快照")
        if not rows:
            return ToolResult(tool="market_bars", status="unavailable", as_of=context.as_of,
                              source="stock_day_qfq",
                              error="没有该证券在 as_of 之前的可用前复权数据")
        collection, source = "stock_day_qfq", "stock_day_qfq"
    else:
        rows = _bars(db, "stock_day", security_id, context.as_of, None, args.days)
        snapshot_id, snapshot_kind, source = None, "raw", "stock_day"
        if not rows:
            return ToolResult(tool="market_bars", status="unavailable", as_of=context.as_of,
                              source=source, error="没有该证券在 as_of 之前的不复权数据")

    if len(rows) < args.days:
        warnings.append(f"历史不足：仅返回 {len(rows)} 根（请求 {args.days} 根）")
    data = {
        "security_id": security_id,
        "name": name,
        "adjusted": args.adjusted,
        "snapshot_id": snapshot_id,
        "snapshot_kind": snapshot_kind,
        "as_of": context.as_of,
        "latest_bar_date": rows[-1].get("date"),
        "count": len(rows),
        "requested_days": args.days,
        "units": {"price": "CNY", "vol": "100股/手", "amount": "CNY"},
        "bars": _format(rows),
    }
    return ToolResult(tool="market_bars", status=status, data=data, as_of=context.as_of,
                      source=source, warnings=warnings)


def calendar(args: CalendarArgs, context: ToolContext) -> ToolResult:
    db = context.database
    selector: dict[str, Any] = {"environment": context.environment, "market": "SH",
                                "is_trading_day": True}
    if args.direction == "future":
        selector["date"] = {"$gte": context.as_of}
        order = 1
    else:
        selector["date"] = {"$lte": context.as_of}
        order = -1
    rows = list(db.trading_calendar_days.find(
        selector, {"_id": 0, "date": 1, "market": 1}, max_time_ms=TIMEOUT_MS)
        .sort("date", order).limit(args.days))
    if not rows:
        return ToolResult(tool="market_calendar", status="unavailable", as_of=context.as_of,
                          source="trading_calendar_days", error="交易日历未采集或无覆盖")
    dates = [row["date"] for row in rows]
    if args.direction == "past":
        dates.reverse()
    return ToolResult(tool="market_calendar", status="ok",
                      data={"market": "SH", "direction": args.direction,
                            "as_of": context.as_of, "dates": dates,
                            "count": len(dates)},
                      as_of=context.as_of, source="trading_calendar_days")
