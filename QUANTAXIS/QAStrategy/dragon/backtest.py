"""Single-security long-only backtest for dragon signals.

Execution assumptions are explicit and conservative: a signal at close ``t`` is
executed at the open of ``t+1``; T+1 forbids same-day sells; a limit-up open
cannot be bought and a limit-down open cannot be sold; fees, stamp duty,
transfer fee and slippage are charged.

Equity is marked at each bar's close **after** any order scheduled for that
bar's open has been executed. A signal-day close therefore never contains a
position that was only bought at the next open.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAIndicator.dragon.limits import limit_prices, limit_ratio

__all__ = ["BacktestResult", "run_backtest"]


@dataclass
class BacktestResult:
    status: str
    security_id: str
    metrics: dict[str, Any]
    trades: list[dict[str, Any]]
    equity_curve: list[dict[str, Any]]
    open_position: Optional[dict[str, Any]]
    audit: dict[str, Any]
    errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "security_id": self.security_id,
            "metrics": self.metrics,
            "trades": self.trades,
            "equity_curve": self.equity_curve,
            "open_position": self.open_position,
            "audit": self.audit,
            "errors": list(self.errors),
        }


def _commission(amount: float, params: Any) -> float:
    return max(amount * params.fee_rate, 5.0) + amount * params.transfer_rate


def _sell_fee(amount: float, params: Any) -> float:
    return _commission(amount, params) + amount * params.stamp_rate


def _max_drawdown(equity: Sequence[float]) -> float:
    peak = -math.inf
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1)
    return worst


def run_backtest(
    security_id: str,
    bars: Sequence[Bar],
    signals: Sequence[dict[str, Any]],
    *,
    name: Optional[str] = None,
    params: Any,
) -> BacktestResult:
    errors: list[str] = []
    ordered = sorted(bars, key=lambda item: item.date)
    if len(ordered) < 3:
        return BacktestResult("unavailable", security_id, {}, [], [],
                              None, {"passed": False, "issues": ["日线不足 3 根"]},
                              ["日线不足 3 根"])
    ratio = limit_ratio(security_id, name)
    by_date = {item["date"]: item for item in signals if item.get("date")}
    cash = float(params.initial_cash)
    shares = 0
    entry: Optional[dict[str, Any]] = None
    pending: Optional[dict[str, Any]] = None
    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    realized = 0.0

    def execute(order: dict[str, Any], bar: Bar, prev_close: float) -> None:
        """Execute a close-of-previous-bar order at ``bar.open``."""
        nonlocal cash, shares, entry, realized
        kind = order["kind"]
        if kind == "buy":
            if shares > 0:
                return
            up, _ = limit_prices(prev_close, ratio)
            if bar.open >= up - 0.005:
                errors.append(f"{bar.date} 涨停开盘，买入拒单")
                return
            price = bar.open * (1 + params.slippage)
            quantity = int((cash / price) // 100) * 100
            if quantity <= 0:
                return
            amount = quantity * price
            fee = _commission(amount, params)
            if amount + fee > cash:
                errors.append(f"{bar.date} 资金不足，买入拒单")
                return
            cash -= amount + fee
            shares = quantity
            entry = {
                "date": bar.date,
                "price": price,
                "shares": quantity,
                "fee": fee,
                "signal_date": order.get("signal_date"),
                "reason": order.get("reason") or "leader_signal",
            }
            return

        if kind != "sell" or shares <= 0 or entry is None:
            return
        if bar.date <= entry["date"]:
            return  # T+1: cannot sell on the entry bar
        _, down = limit_prices(prev_close, ratio)
        if bar.open <= down + 0.005:
            errors.append(f"{bar.date} 跌停开盘，卖出拒单")
            return
        price = bar.open * (1 - params.slippage)
        amount = shares * price
        fee = _sell_fee(amount, params)
        cash += amount - fee
        pnl = (price - entry["price"]) * shares - entry["fee"] - fee
        realized += pnl
        trades.append({
            "entry_date": entry["date"],
            "exit_date": bar.date,
            "entry_price": round(entry["price"], 4),
            "exit_price": round(price, 4),
            "shares": shares,
            "pnl": round(pnl, 4),
            "return": round(pnl / max(entry["price"] * shares, 1e-9), 6),
            "reason": order.get("reason") or "sell_signal",
        })
        shares = 0
        entry = None

    for index, bar in enumerate(ordered):
        # 1) Orders scheduled at the previous close execute at today's open.
        if pending is not None and index > 0:
            execute(pending, bar, ordered[index - 1].close)
            pending = None

        # 2) A close signal schedules an order for the next bar's open.
        signal = by_date.get(bar.date)
        if signal and pending is None:
            kind = signal.get("kind")
            if kind == "buy" and shares == 0:
                pending = {"kind": "buy", "reason": signal.get("reason"),
                           "signal_date": bar.date}
            elif kind == "sell" and shares > 0:
                pending = {"kind": "sell", "reason": signal.get("reason"),
                           "signal_date": bar.date}

        # 3) Holding-time exits are evaluated on the close and scheduled next open.
        if (shares > 0 and entry is not None and pending is None
                and index + 1 < len(ordered)):
            held = sum(1 for item in ordered if entry["date"] <= item.date <= bar.date)
            stop = bar.close / entry["price"] - 1 <= -params.stop_loss_pct
            if held >= params.max_holding_sessions or stop:
                pending = {
                    "kind": "sell",
                    "reason": ("max_holding" if held >= params.max_holding_sessions
                               else "stop_loss"),
                    "signal_date": bar.date,
                }

        # 4) Mark equity at today's close using positions actually held today.
        equity = cash + shares * bar.close
        equity_curve.append({
            "date": bar.date,
            "equity": round(equity, 4),
            "cash": round(cash, 4),
            "position_value": round(shares * bar.close, 4),
        })

    final_equity = equity_curve[-1]["equity"] if equity_curve else params.initial_cash
    total_return = final_equity / params.initial_cash - 1
    days = max(1, len(equity_curve))
    annualized = (final_equity / params.initial_cash) ** (252 / days) - 1
    wins = [trade for trade in trades if trade["pnl"] > 0]
    losses = [trade for trade in trades if trade["pnl"] < 0]
    gross_profit = sum(trade["pnl"] for trade in wins)
    gross_loss = -sum(trade["pnl"] for trade in losses)
    open_position = None
    if shares > 0 and entry is not None:
        last = ordered[-1]
        open_position = {
            "entry_date": entry["date"], "price": round(entry["price"], 4),
            "shares": shares, "last_close": last.close,
            "unrealized": round((last.close - entry["price"]) * shares - entry["fee"], 4),
        }
    equity_values = [item["equity"] for item in equity_curve]
    metrics = {
        "initial_cash": params.initial_cash,
        "final_equity": round(final_equity, 4),
        "total_return": round(total_return, 6),
        "annualized": round(annualized, 6),
        "max_drawdown": round(_max_drawdown(equity_values), 6),
        "trade_count": len(trades),
        "win_rate": round(len(wins) / len(trades), 6) if trades else None,
        "profit_factor": round(gross_profit / gross_loss, 6) if gross_loss > 0 else None,
        "realized_pnl": round(realized, 4),
    }
    t1_violations = [trade for trade in trades if trade["exit_date"] <= trade["entry_date"]]
    equity_dates = [item["date"] for item in equity_curve]
    equity_sorted = equity_dates == sorted(equity_dates)
    reconciled = abs((equity_values[-1] if equity_values else 0)
                     - (cash + shares * ordered[-1].close)) < 0.01
    audit = {
        "passed": reconciled and not t1_violations and equity_sorted,
        "reconciled": reconciled,
        "t_plus_one_ok": not t1_violations,
        "equity_sorted": equity_sorted,
        "equity_days": len(equity_curve),
        "trade_count": len(trades),
        "issues": list(errors) + [
            f"T+1 违规: {trade['entry_date']} -> {trade['exit_date']}"
            for trade in t1_violations
        ] + ([] if equity_sorted else ["净值曲线日期未升序"]),
    }
    return BacktestResult("completed" if not errors else "partial", security_id,
                          metrics, trades, equity_curve, open_position, audit, errors)
