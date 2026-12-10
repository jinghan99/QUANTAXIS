"""账户操作点读取（只读，供缠论 K 线叠加使用）。

数据来源
--------
- 账户与持仓：``QASU.desk.account_repository.AccountRepository``
  - ``backtest`` → ``quantaxis.history``（每交易日一文档）
  - ``realtime`` → ``QAREALTIME.account``（单文档）
- 买卖操作：``quantaxis.account_operations``（``position_open`` / ``position_close``，
  由「持仓管理 → 买入/平仓」写入，含 price / quantity / created_at）

口径
----
- 证券身份统一为 ``SH:600000``（与 desk 账户一致），入参接受 ``SH600000``；
- 时间是**操作发生时间**（UTC ISO），对外转成 Asia/Shanghai 的交易日；
- 导入持仓没有逐笔操作，只能给成本线：``status=partial`` 且 note 明说，
  **不伪造买入日期**；
- 只读，不写任何集合。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from ..desk.account_repository import AccountRepository
from ..desk.market_repository import QueryError

__all__ = ["load_account_overlay", "normalize_security", "local_trade_date"]

SHANGHAI = ZoneInfo("Asia/Shanghai")
SECURITY_RE = re.compile(r"^(SH|SZ|BJ):?(\d{6})$")
MODELS = {"real": "realtime", "backtest": "backtest"}
KINDS = {"position_open": "buy", "position_close": "sell"}
MAX_OPERATIONS = 500
TIMEOUT_MS = 15000


def normalize_security(symbol: str) -> str:
    """``SH600000`` / ``SH:600000`` → ``SH:600000``。"""
    match = SECURITY_RE.fullmatch((symbol or "").strip().upper())
    if not match:
        raise QueryError("symbol 需形如 SH600000 / SH:600000")
    return f"{match.group(1)}:{match.group(2)}"


def local_trade_date(value) -> Optional[str]:
    """UTC ISO 字符串 → Asia/Shanghai 交易日（``YYYY-MM-DD``）。"""
    if not value:
        return None
    text = str(value)
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] if len(text) >= 10 else None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=SHANGHAI)
    return stamp.astimezone(SHANGHAI).date().isoformat()


def _operations(database, security_id: str, model: str, cookie: str,
                start: Optional[str], end: Optional[str]) -> List[dict]:
    query = {
        "account_cookie": cookie,
        "model": model,
        "kind": {"$in": list(KINDS)},
        "security_id": security_id,
    }
    rows = list(database.account_operations.find(
        query, {"_id": 0}, max_time_ms=TIMEOUT_MS,
    ).sort("created_at", 1).limit(MAX_OPERATIONS))
    out = []
    for row in rows:
        date = local_trade_date(row.get("created_at"))
        if date is None:
            continue
        if start and date < start:
            continue
        if end and date > end:
            continue
        kind = str(row.get("kind", "position_open"))
        entry = {
            "date": date,
            "side": KINDS.get(kind, "buy"),
            "kind": kind,
            "price": row.get("price"),
            "quantity": row.get("quantity"),
            "note": str(row.get("note") or "")[:120],
        }
        if row.get("price") is not None and row.get("quantity") is not None:
            price = float(row["price"])
            quantity = float(row["quantity"])
            entry["price"] = price
            entry["quantity"] = quantity
            entry["amount"] = round(price * quantity, 2)
        out.append(entry)
    return out


def load_account_overlay(
    database,
    realtime_database,
    symbol: str,
    source: str = "real",
    account: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> Dict[str, object]:
    """返回账户叠加所需的原始数据（已带状态与说明）。"""
    if source not in MODELS:
        raise QueryError(f"source 只能是 {tuple(MODELS)}")
    model = MODELS[source]
    security_id = normalize_security(symbol)
    from ...QAUtil.runtime_env import current_environment

    repository = AccountRepository(database, realtime_database,
                                   environment=current_environment())

    summaries = (repository.list(model) or {}).get("items", [])
    cookies = [str(item.get("account_cookie")) for item in summaries if item.get("account_cookie")]
    if not cookies:
        return {
            "status": "empty", "model": model, "account": None, "accounts": [],
            "security_id": security_id, "position": None, "operations": [],
            "notes": [f"{'实盘' if source == 'real' else '回测'}账户列表为空"],
        }
    cookie = account or cookies[0]
    if cookie not in cookies:
        raise QueryError(f"账户 {cookie!r} 不存在；可选：{cookies}")

    detail = repository.detail(model, cookie)
    positions = detail.get("positions") or []
    position = next(
        (item for item in positions
         if str(item.get("security_id") or item.get("instrument_id")) == security_id),
        None,
    )
    rows = _operations(database, security_id, model, cookie, start, end)
    valid = [row for row in rows if row.get("price") is not None and row.get("quantity") is not None]
    dropped = len(rows) - len(valid)

    notes: List[str] = []
    if position is not None and not valid:
        notes.append("当前为持仓导入/无逐笔操作：只能显示成本线，买入日期与价位不可推断")
    if dropped:
        notes.append(f"{dropped} 条历史操作缺少价格或数量，未绘制")
    if not position and not valid:
        notes.append("该账户在此标的上没有持仓或操作记录")

    status = "available" if valid else ("partial" if position is not None else "empty")
    return {
        "status": status,
        "model": model,
        "source": source,
        "account": cookie,
        "accounts": cookies,
        "security_id": security_id,
        "trading_day": (detail.get("account") or {}).get("trading_day"),
        "position": None if position is None else {
            "security_id": security_id,
            "quantity": position.get("quantity"),
            "average_price": position.get("average_price"),
            "last_price": position.get("last_price"),
            "market_value": position.get("market_value"),
            "name": position.get("name"),
        },
        "operations": valid,
        "notes": notes,
    }
