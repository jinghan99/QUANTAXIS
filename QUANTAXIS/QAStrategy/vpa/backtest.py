"""Single-stock, long-only, evidence-gated research backtest orchestration."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable

import pandas as pd

from .components import component
from .replay import frames


def run_backtest(bars: pd.DataFrame, parameters: Any, policy: dict[str, Any],
                 request: dict[str, Any], execution: dict[str, Any] | None,
                 decision_time: datetime, actions: list[dict[str, Any]],
                 raw_bars: pd.DataFrame,
                 cancelled: Callable[[], bool], progress: Callable[[int, int], None]) -> dict[str, Any]:
    market = component("QAMarket", "execution")
    account_type = component("QIFI", "account").ResearchAccount
    trade_start = date.fromisoformat(request["trade_start"])
    trading_days = [day for index, day in enumerate(bars["date"])
                    if index + 1 >= parameters.minimum_bars and day >= trade_start]
    if not trading_days:
        return {"status": "unavailable", "errors": ["No sessions remain after the 120-bar warmup"], "events": [], "trades": []}
    if execution is None:
        return {"status": "unavailable", "errors": [
            "Historical listing/ST/suspension/limit/lot evidence is unavailable; no returns were generated"],
            "required_dates": [day.isoformat() for day in trading_days], "events": [], "trades": []}
    by_day = market.validate_reference(execution, request["security_id"], trading_days, decision_time, request["mode"])
    corporate = [row["date"] for row in actions
                 if trading_days[0].isoformat() <= row["date"] <= trading_days[-1].isoformat()
                 and row.get("category") == 1
                 and any(float(row.get(key, 0) or 0) != 0 for key in ("fenhong", "peigu", "songzhuangu", "suogu"))]
    if corporate:
        return {"status": "unsupported", "errors": ["Corporate-action account settlement not implemented for: " + ",".join(corporate)],
                "events": [], "trades": []}
    costs = market.Costs.from_mapping(request["costs"])
    initial = market.decimal_value(request["initial_cash"], "initial_cash", Decimal("0.01"))
    fraction = market.decimal_value(request["maximum_position_fraction"], "maximum_position_fraction", Decimal("0.0001"))
    account = account_type(initial)
    trades: list[dict[str, Any]] = []
    curve = []
    pending = None
    origin = None
    entered_index = None
    last_events: list[dict[str, Any]] = []
    closed_pnl: list[Decimal] = []
    period = max(1, len(trading_days) // 20)
    processed = 0
    for frame in frames(bars, parameters, cancelled):
        day = date.fromisoformat(frame["date"])
        if day < trade_start:
            continue
        index = frame["bar_index"]
        raw_row = raw_bars.iloc[index]
        if raw_row["date"] != day:
            raise ValueError("RAW execution row does not match the strategy frame")
        bar = {key: str(raw_row[key]) for key in ("open", "high", "low", "close")}
        bar["date"] = frame["date"]
        if pending is not None:
            side = pending["side"]
            matched = market.opening_fill(side, bar, by_day[frame["date"]], costs)
            trade = dict(seq=len(trades) + 1, date=frame["date"], side=side,
                         signal_date=pending["signal_date"], reason=pending["reason"],
                         origin_event_id=pending.get("origin_event_id"), status=matched["status"],
                         quantity=0, price=None, fee=None, realized_pnl=None)
            if matched["status"] == "filled":
                price = matched["price"]
                if side == "buy":
                    equity = account.cash + Decimal(bar["open"]) * account.quantity
                    budget = min(account.cash, equity * fraction)
                    quantity = market.affordable_quantity(budget, price, by_day[frame["date"]], costs)
                    if quantity:
                        fee = costs.fee("buy", price * quantity)
                        account.buy(day, quantity, price, fee)
                        origin, entered_index = pending["origin_event_id"], index
                        trade.update(quantity=quantity, price=str(price), fee=str(fee))
                    else:
                        trade.update(status="rejected", reason="budget_below_minimum_lot_and_fees")
                else:
                    quantity = account.sellable(day)
                    if quantity:
                        fee = costs.fee("sell", price * quantity)
                        pnl = account.sell(day, quantity, price, fee)
                        closed_pnl.append(pnl)
                        trade.update(quantity=quantity, price=str(price), fee=str(fee), realized_pnl=str(pnl))
                        origin = entered_index = None
                    else:
                        trade.update(status="rejected", reason="no_T_plus_1_sellable_position")
            else:
                trade["reason"] = matched["reason"]
            trades.append(trade)
            pending = None
        current_events = frame["events"]
        new_bearish = [event for event in current_events if event["direction"] == "bearish"
                       and event["status"] == "confirmed" and event["confirmed_on"] == frame["date"]]
        if account.quantity:
            origin_failed = any(event["event_id"] == origin and event["status"] == "failed" for event in current_events)
            held = index - entered_index + 1 if entered_index is not None else 0
            reason = ("originating_event_failed" if origin_failed else "opposing_confirmed_event" if new_bearish
                      else "maximum_holding_sessions" if held >= request["maximum_holding_sessions"] else None)
            if reason:
                pending = {"side": "sell", "signal_date": frame["date"], "reason": reason, "origin_event_id": origin}
        elif frame["outlook"]["evidence_strength"] != "conflicting":
            entries = [event for event in current_events if event["kind"] in policy["entry_events"]
                       and event["status"] == "confirmed" and event["confirmed_on"] == frame["date"]]
            if entries:
                event = entries[-1]
                pending = {"side": "buy", "signal_date": frame["date"], "reason": event["kind"],
                           "origin_event_id": event["event_id"]}
        curve.append(account.snapshot(day, Decimal(bar["close"])))
        last_events = current_events
        processed += 1
        if processed % period == 0:
            progress(processed, len(trading_days))
    if not curve:
        return {"status": "cancelled" if cancelled() else "unavailable", "errors": [], "events": [], "trades": trades}
    peak = initial
    drawdown = Decimal("0")
    for point in curve:
        equity = Decimal(point["equity"])
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
    return {"status": "cancelled" if cancelled() else "completed", "events": last_events, "trades": trades,
            "equity_curve": curve, "metrics": {
                "initial_cash": str(initial), "final_equity": curve[-1]["equity"],
                "total_return": float(Decimal(curve[-1]["equity"]) / initial - 1),
                "maximum_drawdown": float(drawdown), "closed_trades": len(closed_pnl),
                "win_rate": sum(pnl > 0 for pnl in closed_pnl) / len(closed_pnl) if closed_pnl else None,
                "fees_paid": str(account.fees_paid), "open_quantity": account.quantity},
            "unexecuted_end_signal": pending, "policy_version": policy["version"],
            "execution_quality": "research_approximation_daily_open",
            "benchmark": {"kind": "cash_no_interest", "total_return": 0.0},
            "production_eligible": False, "executable": False}
