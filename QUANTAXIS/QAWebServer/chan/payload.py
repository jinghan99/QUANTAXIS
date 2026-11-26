"""缠论只读 JSON 端点：参数解析与响应构造（不依赖 Tornado）。

对应任务 P5-01 / P5-02：先把 ``to_chart_payload`` / ``to_table_rows``
以纯函数形式暴露，再由 ``chanhandler`` 包装为 HTTP 接口。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, List, Sequence

from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.chart import to_chart_payload, to_table_rows
from QUANTAXIS.QAIndicator.chan.engine import analyze
from QUANTAXIS.QAIndicator.chan.params import ChanParams

__all__ = ["parse_query", "parse_insight_query", "build_chart", "build_table",
           "parse_account_ops_query", "build_account_overlay", "parse_score_query",
           "parse_coverage_query",
           "ALLOWED_FREQS"]

ALLOWED_FREQS = ("1m", "5m", "15m", "30m", "60m", "D", "W", "M")
_ALLOWED_BASIS = ("xd", "bi")
_ALLOWED_ADJUST = ("raw", "qfq")
#: 表格顺序：asc=最早在前，desc=最新在前
_ALLOWED_ORDER = ("asc", "desc")
_MAX_LIMIT = 5000
_MAX_SPAN_DAYS = 365 * 12


def _need(params: Dict[str, str], key: str) -> str:
    v = (params.get(key) or "").strip()
    if not v:
        raise ValueError(f"缺少参数 {key}")
    return v


def parse_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析并校验查询参数；非法时抛 ``ValueError``。"""
    symbol = _need(params, "symbol").upper()
    if not (symbol[:2] in ("SH", "SZ", "BJ") and symbol[2:].isdigit() and len(symbol) == 8):
        raise ValueError("symbol 需形如 SH600000")

    freq = (params.get("freq") or "D").strip()
    if freq not in ALLOWED_FREQS:
        raise ValueError(f"freq 非法，可选：{ALLOWED_FREQS}")

    start = _need(params, "start")
    end = _need(params, "end")
    try:
        s_dt = datetime.strptime(start, "%Y-%m-%d")
        e_dt = datetime.strptime(end, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("start/end 需为 YYYY-MM-DD") from exc
    if s_dt > e_dt:
        raise ValueError("start 不能晚于 end")
    if (e_dt - s_dt).days > _MAX_SPAN_DAYS:
        raise ValueError(f"时间跨度不得超过 {_MAX_SPAN_DAYS} 天")

    basis = (params.get("basis") or "bi").strip()
    if basis not in _ALLOWED_BASIS:
        raise ValueError(f"basis 非法，可选：{_ALLOWED_BASIS}")

    adjust = (params.get("adjust") or "qfq").strip().lower()
    if adjust not in _ALLOWED_ADJUST:
        raise ValueError(f"adjust 非法，可选：{_ALLOWED_ADJUST}")

    order = (params.get("order") or "asc").strip().lower()
    if order not in _ALLOWED_ORDER:
        raise ValueError(f"order 非法，可选：{_ALLOWED_ORDER}")

    try:
        limit = int(params.get("limit") or 500)
        offset = int(params.get("offset") or 0)
    except ValueError as exc:
        raise ValueError("limit/offset 需为整数") from exc
    if not (1 <= limit <= _MAX_LIMIT):
        raise ValueError(f"limit 需在 1~{_MAX_LIMIT}")
    if offset < 0:
        raise ValueError("offset 不能为负")

    return {
        "symbol": symbol,
        "code": symbol[2:],
        "freq": freq,
        "start": start,
        "end": end,
        "basis": basis,
        "adjust": adjust,
        "order": order,
        "limit": limit,
        "offset": offset,
    }


_INSIGHT_STOP_MODES = ("trailing", "signal", "none")


def parse_insight_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析 ``/chan/insight`` 参数；只有日线支持跨日 horizon 概率。

    洞察/回测保持不复权口径：前复权序列会随除权锚点变化，跨历史回测口径
    与图表共用 ``adjust``；默认前复权。
    """
    q = parse_query({**params, "freq": params.get("freq") or "D"})
    if q["freq"] != "D":
        raise ValueError("insight 仅支持日线（freq=D），其他级别请切回日线")
    # 结构与成交同口径：允许 raw/qfq，由请求显式选择。
    history_start = (params.get("history_start") or "2020-01-01").strip()
    try:
        history_dt = datetime.strptime(history_start, "%Y-%m-%d")
        start_dt = datetime.strptime(str(q["start"]), "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("history_start 需为 YYYY-MM-DD") from exc
    if history_dt > start_dt:
        raise ValueError("history_start 不能晚于 start")
    stop_mode = (params.get("stop_mode") or "trailing").strip()
    if stop_mode not in _INSIGHT_STOP_MODES:
        raise ValueError(f"stop_mode 非法，可选：{_INSIGHT_STOP_MODES}")
    try:
        trail_pct = float(params.get("trail_pct") or 0.08)
    except ValueError as exc:
        raise ValueError("trail_pct 需为数字") from exc
    if not 0.01 <= trail_pct <= 0.5:
        raise ValueError("trail_pct 需在 0.01~0.5")
    return {**q, "history_start": history_start, "stop_mode": stop_mode,
            "trail_pct": trail_pct}


def _params_of(q: Dict[str, object]) -> ChanParams:
    return ChanParams(zs_basis=str(q["basis"]))


def build_chart(bars: Sequence[RawBar], q: Dict[str, object]) -> Dict[str, object]:
    """构造图表响应（与 demo 使用同一 payload 结构）。"""
    res = analyze(bars, _params_of(q))
    payload = to_chart_payload(res)
    payload["meta"]["state"] = res.state
    payload["meta"]["notes"] = res.notes
    payload["meta"]["params_hash"] = res.params_hash
    payload["meta"]["adjustment"] = q.get("adjust", "qfq")
    payload["meta"]["source"] = q.get("source") or {}
    return payload


def build_table(bars: Sequence[RawBar], q: Dict[str, object]) -> Dict[str, object]:
    """构造表格响应（分页）。"""
    res = analyze(bars, _params_of(q))
    rows: List[Dict[str, object]] = to_table_rows(res)
    if q.get("order") == "desc":
        # 最新在前：先整体倒序再分页，这样 offset=0 就是最近的 bar
        rows = list(reversed(rows))
    offset = int(q["offset"])
    limit = int(q["limit"])
    return {
        "meta": {
            "symbol": res.symbol,
            "freq": res.freq,
            "params_hash": res.params_hash,
            "state": res.state,
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "schema_version": 1,
            "adjustment": q.get("adjust", "qfq"),
            "source": q.get("source") or {},
        },
        "rows": rows[offset : offset + limit],
    }


def parse_replay_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析 ``/chan/replay`` 参数（日线、raw、逐根窗口）。"""
    from ...QAStrategy.chan.replay import (
        DEFAULT_REPLAY_WINDOW,
        MAX_REPLAY_WINDOW,
    )

    q = parse_insight_query(params)
    try:
        window = int(params.get("window") or DEFAULT_REPLAY_WINDOW)
    except ValueError as exc:
        raise ValueError("window 需为整数") from exc
    if not (1 <= window <= MAX_REPLAY_WINDOW):
        raise ValueError(f"window 需在 1~{MAX_REPLAY_WINDOW}")
    return {**q, "window": window}


_ACCOUNT_SOURCES = ("real", "backtest")


def parse_account_ops_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析 ``/chan/account-ops`` 参数（只读账户操作点）。"""
    symbol = (params.get("symbol") or "").strip().upper()
    if not symbol:
        raise ValueError("symbol 必填（形如 SH600000 / SH:600000）")
    if not re.fullmatch(r"(SH|SZ|BJ):?\d{6}", symbol):
        raise ValueError("symbol 需形如 SH600000 / SH:600000")
    source = (params.get("source") or "real").strip().lower()
    if source not in _ACCOUNT_SOURCES:
        raise ValueError(f"source 只能是 {_ACCOUNT_SOURCES}")
    account = (params.get("account") or "").strip() or None
    if account is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,39}", account):
        raise ValueError("account 格式非法")
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    dates = {}
    for key in ("start", "end"):
        value = (params.get(key) or "").strip() or None
        if value is not None and not date_re.fullmatch(value):
            raise ValueError(f"{key} 需为 YYYY-MM-DD")
        dates[key] = value
    if dates["start"] and dates["end"] and dates["start"] > dates["end"]:
        raise ValueError("start 不能晚于 end")
    return {
        "symbol": symbol,
        "source": source,
        "account": account,
        "start": dates["start"],
        "end": dates["end"],
    }


def build_account_overlay(raw: Dict[str, object]) -> Dict[str, object]:
    """把 QASU 读取结果映射为前端契约（纯函数，不做数据访问）。"""
    items = []
    for row in raw.get("operations") or []:
        if row.get("price") is None or row.get("quantity") is None:
            continue
        items.append({
            "date": row.get("date"),
            "side": row.get("side"),
            "price": round(float(row["price"]), 4),
            "quantity": float(row["quantity"]),
            "amount": round(float(row.get("amount") or 0.0), 2),
            "kind": row.get("kind"),
            "note": row.get("note") or "",
        })
    position = raw.get("position")
    holding = None
    if position is not None:
        holding = {
            "security_id": position.get("security_id"),
            "name": position.get("name") or "",
            "quantity": float(position.get("quantity") or 0.0),
            "average_price": (None if position.get("average_price") is None
                              else round(float(position["average_price"]), 4)),
            "last_price": (None if position.get("last_price") is None
                           else round(float(position["last_price"]), 4)),
            "market_value": (None if position.get("market_value") is None
                             else round(float(position["market_value"]), 2)),
        }
    return {
        "status": raw.get("status", "empty"),
        "meta": {
            "source": raw.get("source"),
            "model": raw.get("model"),
            "account": raw.get("account"),
            "accounts": list(raw.get("accounts") or []),
            "security_id": raw.get("security_id"),
            "trading_day": raw.get("trading_day"),
            "notes": list(raw.get("notes") or []),
        },
        "holding": holding,
        "items": items,
    }


def parse_score_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析 ``/chan/score`` 参数（单股质量分，只读）。"""
    symbol = (params.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"(SH|SZ|BJ):?\d{6}", symbol):
        raise ValueError("symbol 需形如 SH600000 / SH:600000")
    basis = (params.get("basis") or "bi").strip().lower()
    if basis not in ("bi", "xd"):
        raise ValueError("basis 非法，可选：('bi','xd')")
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    values = {}
    for key, default in (("start", "2025-01-01"), ("end", None),
                         ("history_start", "2020-01-02")):
        raw = (params.get(key) or "").strip() or default
        if raw is None:
            values[key] = None
            continue
        if not date_re.fullmatch(raw):
            raise ValueError(f"{key} 需为 YYYY-MM-DD")
        values[key] = raw
    if values["end"] is None:
        from datetime import date as _date
        values["end"] = _date.today().isoformat()
    if values["history_start"] > values["start"]:
        raise ValueError("history_start 不能晚于 start")
    if values["start"] > values["end"]:
        raise ValueError("start 不能晚于 end")
    normalized = symbol.replace(":", "")
    return {
        "symbol": normalized,
        "market": normalized[:2],
        "code": normalized[2:],
        "basis": basis,
        **values,
    }


def parse_coverage_query(params: Dict[str, str]) -> Dict[str, object]:
    """解析 ``/chan/coverage`` 参数（单标的行情覆盖，只读）。"""
    symbol = (params.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"(SH|SZ|BJ):?\d{6}", symbol):
        raise ValueError("symbol 需形如 SH600000 / SH:600000")
    normalized = symbol.replace(":", "")
    return {"symbol": normalized, "market": normalized[:2], "code": normalized[2:]}
