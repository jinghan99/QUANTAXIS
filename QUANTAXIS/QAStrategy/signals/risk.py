"""持仓止损/止盈消息（跨策略风控规则，纯计算）。

规则优先级
----------
1. 已有计划价（``funnel_position_tasks.stop_price/target_price``）：收盘价触发计划价；
2. 没有计划价时，用设置中的百分比阈值（``stop_loss_pct`` / ``take_profit_pct``）
   比较持仓均价。

两种口径在 ``metrics.basis`` 中显式标注，不把阈值触犯描述成计划价触发；缺少
收盘价或均价时该持仓不出消息，只在来源回执里记一条缺口说明。
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .contracts import SignalMessage

__all__ = ["build_messages"]

CHANNEL = "risk"


def _pct(value: float) -> float:
    return round(value * 100.0, 4)


def build_messages(position: Mapping[str, Any], *, as_of: str, close: float,
                   close_date: Optional[str], settings: Mapping[str, Any]) -> List[SignalMessage]:
    """按计划价或百分比阈值生成止损/止盈消息。"""
    security_id = str(position.get("security_id") or "")
    if not security_id or not close or float(close) <= 0:
        return []
    average = position.get("average_price")
    average_price = float(average) if average not in (None, "") else None
    plans = [plan for plan in (position.get("plans") or []) if isinstance(plan, Mapping)]
    name = str(position.get("name") or "")
    scope = "position"
    messages: List[SignalMessage] = []
    direction = close_date or as_of
    pnl_pct = None
    if average_price:
        pnl_pct = _pct(float(close) / average_price - 1.0)

    metrics: Dict[str, Any] = {
        "close": round(float(close), 4),
        "close_date": close_date,
        "average_price": round(average_price, 4) if average_price else None,
        "pnl_pct": pnl_pct,
        "quantity": position.get("quantity"),
        "accounts": [item.get("account_cookie") for item in (position.get("accounts") or [])],
    }

    stop = next((plan for plan in plans
                 if plan.get("stop_price") not in (None, "")), None)
    target = next((plan for plan in plans
                   if plan.get("target_price") not in (None, "")), None)

    if settings["types"].get("stop_loss", True):
        if stop is not None:
            stop_price = float(stop["stop_price"])
            if float(close) <= stop_price:
                messages.append(SignalMessage(
                    channel=CHANNEL, signal_type="stop_loss", scope=scope,
                    security_id=security_id, name=name, as_of=as_of,
                    observed_on=direction, confirmed_on=direction,
                    severity="critical", direction="bearish",
                    title="持仓跌破计划止损价",
                    summary=(f"收盘 {round(float(close), 2)} 已跌破计划止损价 "
                             f"{round(stop_price, 2)}（计划日 {stop.get('as_of_date') or '—'}，"
                             f"盈亏 {pnl_pct if pnl_pct is not None else '—'}%）；"
                             "按计划执行前先核对成交与跌停约束。"),
                    metrics={**metrics, "stop_price": round(stop_price, 4),
                             "basis": "plan", "plan_run_id": stop.get("run_id")},
                    link=f"/market/kline?security={security_id}",
                    source={"channel": CHANNEL, "basis": "plan",
                            "plan_run_id": stop.get("run_id")},
                ))
        elif average_price:
            threshold = float(settings["params"].get("stop_loss_pct") or 8.0)
            if pnl_pct is not None and pnl_pct <= -threshold:
                messages.append(SignalMessage(
                    channel=CHANNEL, signal_type="stop_loss", scope=scope,
                    security_id=security_id, name=name, as_of=as_of,
                    observed_on=direction, confirmed_on=direction,
                    severity="critical", direction="bearish",
                    title="持仓浮亏触及止损阈值",
                    summary=(f"收盘 {round(float(close), 2)} 相对均价 "
                             f"{round(average_price, 2)} 浮亏 {pnl_pct}%，"
                             f"已达到设置的止损阈值 -{threshold}%（无计划止损价，按阈值口径）。"),
                    metrics={**metrics, "stop_loss_pct": threshold, "basis": "threshold"},
                    link=f"/market/kline?security={security_id}",
                    source={"channel": CHANNEL, "basis": "threshold"},
                ))

    if settings["types"].get("take_profit", True):
        if target is not None:
            target_price = float(target["target_price"])
            if float(close) >= target_price:
                messages.append(SignalMessage(
                    channel=CHANNEL, signal_type="take_profit", scope=scope,
                    security_id=security_id, name=name, as_of=as_of,
                    observed_on=direction, confirmed_on=direction,
                    severity="info", direction="bullish",
                    title="持仓触及计划止盈价",
                    summary=(f"收盘 {round(float(close), 2)} 已达到计划止盈价 "
                             f"{round(target_price, 2)}（计划日 {target.get('as_of_date') or '—'}，"
                             f"盈亏 {pnl_pct if pnl_pct is not None else '—'}%）。"),
                    metrics={**metrics, "target_price": round(target_price, 4),
                             "basis": "plan", "plan_run_id": target.get("run_id")},
                    link=f"/market/kline?security={security_id}",
                    source={"channel": CHANNEL, "basis": "plan",
                            "plan_run_id": target.get("run_id")},
                ))
        elif average_price:
            threshold = float(settings["params"].get("take_profit_pct") or 15.0)
            if pnl_pct is not None and pnl_pct >= threshold:
                messages.append(SignalMessage(
                    channel=CHANNEL, signal_type="take_profit", scope=scope,
                    security_id=security_id, name=name, as_of=as_of,
                    observed_on=direction, confirmed_on=direction,
                    severity="info", direction="bullish",
                    title="持仓浮盈触及止盈阈值",
                    summary=(f"收盘 {round(float(close), 2)} 相对均价 "
                             f"{round(average_price, 2)} 浮盈 {pnl_pct}%，"
                             f"已达到设置的止盈阈值 +{threshold}%（无计划止盈价，按阈值口径）。"),
                    metrics={**metrics, "take_profit_pct": threshold, "basis": "threshold"},
                    link=f"/market/kline?security={security_id}",
                    source={"channel": CHANNEL, "basis": "threshold"},
                ))
    return messages
