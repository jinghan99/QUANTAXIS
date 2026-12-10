"""只读策略与系统工具：趋势榜、漏斗候选、信号消息、系统数据就绪。

这些工具只查询既有研究结果集合，不启动扫描、不写库、不下单。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..contracts import ToolContext, ToolResult

TIMEOUT_MS = 15000


class TrendArgs(BaseModel):
    board_kind: Literal["long_60", "launch_20"] = Field(
        default="long_60", description="long_60=中期趋势榜，launch_20=趋势启动榜")
    board: Literal["all", "sh", "sz", "bj", "cyb", "kcb"] = Field(
        default="all", description="板块过滤，all=全部")
    limit: int = Field(default=10, ge=1, le=50, description="返回条数")


class FunnelArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=50, description="返回条数")
    signal: Literal["buy", "watch", "skip"] | None = Field(
        default=None, description="按信号过滤，不填返回全部")


class SignalsArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=50, description="返回条数")
    severity: Literal["info", "warning", "critical"] | None = Field(
        default=None, description="按重要级别过滤")


class _ReadinessArgs(BaseModel):
    pass


def trend_ranking(args: TrendArgs, context: ToolContext) -> ToolResult:
    db = context.database
    run = db.trend_daily_runs.find_one(
        {"environment": context.environment, "board_kind": args.board_kind,
         "status": "completed", "as_of_date": {"$lte": context.as_of}},
        {"_id": 0, "run_id": 1, "as_of_date": 1, "eligible_count": 1, "strong_count": 1,
         "scored_count": 1, "coverage": 1, "params_version": 1},
        sort=[("as_of_date", -1), ("finished_at", -1)], max_time_ms=TIMEOUT_MS)
    if not run:
        return ToolResult(tool="strategy_trend_ranking", status="empty", as_of=context.as_of,
                          source="trend_daily_runs",
                          error="没有该榜单在 as_of 之前的完成记录")
    selector: dict[str, Any] = {"environment": context.environment,
                                "board_kind": args.board_kind,
                                "as_of_date": run["as_of_date"]}
    if args.board != "all":
        selector["board"] = args.board
    rows = list(db.trend_daily_scores.find(
        selector,
        {"_id": 0, "security_id": 1, "name": 1, "board": 1, "pool": 1, "rank": 1,
         "trend_score": 1, "ema3_score": 1, "strong": 1, "tags": 1, "close": 1,
         "filter_status": 1},
        max_time_ms=TIMEOUT_MS).sort([("trend_score", -1), ("security_id", 1)]).limit(args.limit))
    warnings = []
    if run["as_of_date"] != context.as_of:
        warnings.append(f"榜单日期为 {run['as_of_date']}，不是 {context.as_of}")
    if not rows:
        return ToolResult(tool="strategy_trend_ranking", status="empty",
                          data={"as_of_date": run["as_of_date"], "board_kind": args.board_kind,
                                "board": args.board, "items": []},
                          as_of=context.as_of, source="trend_daily_scores",
                          warnings=warnings, error="该榜单没有符合条件的评分记录")
    items = [{
        "security_id": row.get("security_id"),
        "name": row.get("name") or "名称未采集",
        "board": row.get("board"),
        "pool": row.get("pool"),
        "rank": row.get("rank"),
        "trend_score": row.get("trend_score"),
        "ema3_score": row.get("ema3_score"),
        "strong": bool(row.get("strong")),
        "tags": row.get("tags") or [],
        "close": row.get("close"),
    } for row in rows]
    return ToolResult(
        tool="strategy_trend_ranking", status="ok",
        data={"as_of_date": run["as_of_date"], "board_kind": args.board_kind,
              "board": args.board, "run_id": run.get("run_id"),
              "eligible_count": run.get("eligible_count"),
              "strong_count": run.get("strong_count"),
              "scored_count": run.get("scored_count"),
              "params_version": run.get("params_version"),
              "items": items},
        as_of=context.as_of, source="trend_daily_runs/trend_daily_scores",
        warnings=warnings)


def funnel_candidates(args: FunnelArgs, context: ToolContext) -> ToolResult:
    db = context.database
    run = db.funnel_scan_runs.find_one(
        {"environment": context.environment, "status": {"$in": ["completed", "partial",
                                                                "unavailable", "failed"]}},
        {"_id": 0, "run_id": 1, "status": 1, "parameters": 1, "created_at": 1,
         "blocking_reasons": 1, "result": 1, "parameter_version": 1},
        sort=[("created_at", -1)], max_time_ms=TIMEOUT_MS)
    if not run:
        return ToolResult(tool="strategy_funnel_candidates", status="empty",
                          as_of=context.as_of, source="funnel_scan_runs",
                          error="还没有漏斗扫描记录")
    as_of_date = (run.get("parameters") or {}).get("as_of_date")
    if as_of_date and as_of_date > context.as_of:
        return ToolResult(tool="strategy_funnel_candidates", status="unavailable",
                          as_of=context.as_of, source="funnel_scan_runs",
                          error=f"最近一次扫描日期 {as_of_date} 晚于 as_of，已拒绝使用")
    if run.get("status") in ("unavailable", "failed"):
        return ToolResult(
            tool="strategy_funnel_candidates", status="unavailable",
            data={"run_id": run.get("run_id"), "as_of_date": as_of_date,
                  "blocking_reasons": run.get("blocking_reasons") or []},
            as_of=context.as_of, source="funnel_scan_runs",
            error=f"最近一次扫描状态为 {run.get('status')}，没有可用候选")
    selector: dict[str, Any] = {"environment": context.environment, "run_id": run["run_id"]}
    if args.signal:
        selector["signal"] = args.signal
    rows = list(db.funnel_scan_candidates.find(
        selector,
        {"_id": 0, "security_id": 1, "name": 1, "signal": 1, "profile_type": 1,
         "sector": 1, "scores": 1, "reasons": 1, "production_eligible": 1, "status": 1},
        max_time_ms=TIMEOUT_MS).sort([("scores.total", -1), ("security_id", 1)])
        .limit(args.limit))
    items = [{
        "security_id": row.get("security_id"),
        "name": row.get("name") or "名称未采集",
        "signal": row.get("signal"),
        "profile_type": row.get("profile_type"),
        "sector": row.get("sector"),
        "total_score": (row.get("scores") or {}).get("total"),
        "production_eligible": bool(row.get("production_eligible")),
        "reasons": (row.get("reasons") or [])[:6],
    } for row in rows]
    warnings = []
    if run.get("status") == "partial":
        warnings.append("最近一次扫描状态为 partial，结果可能不完整")
    if not items:
        return ToolResult(tool="strategy_funnel_candidates", status="empty",
                          data={"run_id": run.get("run_id"), "as_of_date": as_of_date,
                                "items": []},
                          as_of=context.as_of, source="funnel_scan_candidates",
                          warnings=warnings, error="该次扫描没有候选")
    return ToolResult(
        tool="strategy_funnel_candidates", status="ok",
        data={"run_id": run.get("run_id"), "as_of_date": as_of_date,
              "run_status": run.get("status"),
              "parameter_version": run.get("parameter_version"),
              "items": items},
        as_of=context.as_of, source="funnel_scan_runs/funnel_scan_candidates",
        warnings=warnings)


def recent_signals(args: SignalsArgs, context: ToolContext) -> ToolResult:
    db = context.database
    selector: dict[str, Any] = {"environment": context.environment}
    if args.severity:
        selector["severity"] = args.severity
    rows = list(db.signal_messages.find(
        selector,
        {"_id": 0, "message_id": 1, "title": 1, "security_id": 1, "name": 1,
         "severity": 1, "direction": 1, "signal_label": 1, "as_of": 1, "confirmed_on": 1,
         "summary": 1, "scope_label": 1, "read_at": 1},
        max_time_ms=TIMEOUT_MS).sort("created_at", -1).limit(args.limit))
    if not rows:
        return ToolResult(tool="signals_recent", status="empty", as_of=context.as_of,
                          source="signal_messages", error="没有符合条件的信号消息")
    return ToolResult(
        tool="signals_recent", status="ok",
        data={"items": [{
            "message_id": row.get("message_id"),
            "title": row.get("title"),
            "security_id": row.get("security_id"),
            "name": row.get("name") or "名称未采集",
            "severity": row.get("severity"),
            "direction": row.get("direction"),
            "signal_label": row.get("signal_label"),
            "as_of": row.get("as_of"),
            "confirmed_on": row.get("confirmed_on"),
            "scope": row.get("scope_label"),
            "summary": row.get("summary"),
            "read": bool(row.get("read_at")),
        } for row in rows]},
        as_of=context.as_of, source="signal_messages")


def system_readiness(args: _ReadinessArgs, context: ToolContext) -> ToolResult:
    db = context.database
    counts = {}
    for name in ("stock_list", "stock_day", "stock_day_qfq",
                 "stock_day_qfq_canonical", "signal_messages"):
        try:
            counts[name] = int(db[name].estimated_document_count(maxTimeMS=TIMEOUT_MS))
        except Exception:  # noqa: BLE001 - 单个集合不可用不阻断整体
            counts[name] = None
    status = "ok" if counts.get("stock_day") else "partial"
    warnings = [] if counts.get("stock_day") else ["stock_day 为空，行情尚未采集"]
    return ToolResult(tool="system_readiness", status=status,
                      data={"environment": context.environment, "as_of": context.as_of,
                            "counts": counts,
                            "qfq_canonical_covered": bool(counts.get("stock_day_qfq_canonical"))},
                      as_of=context.as_of, source="quantaxis", warnings=warnings)
