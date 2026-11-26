"""逐笔台账与回测对账（纯计算，不读数据库、不写文件）。

把 :class:`~QUANTAXIS.QAStrategy.chan.backtest.BacktestResult` 的买卖成交
配对成“回合”，并核对净值、现金、已实现/未实现盈亏和绩效指标是否自洽。

本模块只做计算，数据读取由调用方（``QAFetch.chan.loader``）负责。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .backtest import BacktestResult
from .broker import Trade

__all__ = [
    "RoundTrip",
    "TradeAudit",
    "audit_backtest",
    "build_ledger",
    "normalize_symbol",
]

MONEY_TOLERANCE = 0.01
RATIO_TOLERANCE = 1e-6


def normalize_symbol(value: str) -> str:
    """``SH600000`` / ``600000`` / ``SH:600000`` -> ``SH:600000``。"""
    raw = (value or "").strip().upper().replace(":", "")
    if len(raw) == 6 and raw.isdigit():
        if raw.startswith(("4", "8", "92")):
            market = "BJ"
        elif raw.startswith(("6", "9")):
            market = "SH"
        elif raw.startswith(("0", "2", "3")):
            market = "SZ"
        else:
            return value
        return f"{market}:{raw}"
    if len(raw) == 8 and raw[:2] in ("SH", "SZ", "BJ") and raw[2:].isdigit():
        return f"{raw[:2]}:{raw[2:]}"
    return value


def _finite(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _max_drawdown(equity: Sequence[float]) -> float:
    if not equity:
        return 0.0
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


@dataclass
class RoundTrip:
    """一笔买入到卖出（或期末未平仓）的完整记录。"""

    security_id: str
    status: str  # closed / open
    entry_dt: datetime
    entry_price: float
    entry_shares: int
    entry_amount: float
    entry_fee: float
    signal_uid: str = ""
    signal_type: str = ""
    signal_dt: Optional[datetime] = None
    signal_confirm_dt: Optional[datetime] = None
    exit_dt: Optional[datetime] = None
    exit_price: Optional[float] = None
    exit_shares: int = 0
    exit_amount: Optional[float] = None
    exit_fee: Optional[float] = None
    exit_reason: str = ""
    exit_stop_price: Optional[float] = None
    exit_peak_price: Optional[float] = None
    pnl: Optional[float] = None
    return_pct: Optional[float] = None
    holding_days: Optional[int] = None
    holding_bars: Optional[int] = None
    mark_price: Optional[float] = None
    unrealized_pnl: Optional[float] = None

    @property
    def entry_cost(self) -> float:
        return self.entry_amount + self.entry_fee

    def to_dict(self) -> dict:
        return {
            "security_id": self.security_id,
            "status": self.status,
            "signal_uid": self.signal_uid,
            "signal_type": self.signal_type,
            "signal_dt": _dt(self.signal_dt),
            "signal_confirm_dt": _dt(self.signal_confirm_dt),
            "entry_dt": _dt(self.entry_dt),
            "entry_price": round(self.entry_price, 4),
            "entry_shares": self.entry_shares,
            "entry_amount": round(self.entry_amount, 4),
            "entry_fee": round(self.entry_fee, 4),
            "exit_dt": _dt(self.exit_dt),
            "exit_price": None if self.exit_price is None else round(self.exit_price, 4),
            "exit_shares": self.exit_shares,
            "exit_amount": None if self.exit_amount is None else round(self.exit_amount, 4),
            "exit_fee": None if self.exit_fee is None else round(self.exit_fee, 4),
            "exit_reason": self.exit_reason,
            "exit_stop_price": (None if self.exit_stop_price is None
                                else round(self.exit_stop_price, 4)),
            "exit_peak_price": (None if self.exit_peak_price is None
                                else round(self.exit_peak_price, 4)),
            "pnl": None if self.pnl is None else round(self.pnl, 4),
            "return_pct": (None if self.return_pct is None
                           else round(self.return_pct, 6)),
            "holding_days": self.holding_days,
            "holding_bars": self.holding_bars,
            "mark_price": None if self.mark_price is None else round(self.mark_price, 4),
            "unrealized_pnl": (None if self.unrealized_pnl is None
                               else round(self.unrealized_pnl, 4)),
        }


def _dt(value: Optional[datetime]) -> Optional[str]:
    return None if value is None else value.isoformat(sep=" ")


def _signal_meta(signals: Iterable[Any]) -> Dict[str, Any]:
    return {getattr(item, "uid", ""): item for item in signals
            if getattr(item, "uid", "")}


def build_ledger(
    result: BacktestResult,
    bars: Sequence[Any],
    signals: Iterable[Any] = (),
    symbol: Optional[str] = None,
) -> tuple[List[RoundTrip], List[str]]:
    """按买卖顺序配对成交；返回（回合列表，配对问题列表）。"""
    security_id = normalize_symbol(
        symbol or getattr(result, "symbol", "") or
        (getattr(bars[0], "symbol", "") if bars else ""))
    meta = _signal_meta(signals)
    index_by_dt = {getattr(bar, "dt"): i for i, bar in enumerate(bars)}
    last_bar = bars[-1] if bars else None
    trips: List[RoundTrip] = []
    issues: List[str] = []
    current: Optional[RoundTrip] = None
    current_buy: Optional[Trade] = None

    for trade in result.trades:
        amount_gap = abs(float(trade.amount) - float(trade.price) * trade.shares)
        if amount_gap > MONEY_TOLERANCE:
            issues.append(
                f"{trade.dt:%Y-%m-%d} {trade.side} 成交额与价格×股数不符："
                f"{trade.amount} vs {trade.price}×{trade.shares}")
        if trade.side == "buy":
            if current is not None:
                issues.append(
                    f"{trade.dt:%Y-%m-%d} 尚有未平仓买入（{current.entry_dt:%Y-%m-%d}）"
                    "却出现新的买入")
            signal = meta.get(trade.signal_uid)
            current = RoundTrip(
                security_id=security_id,
                status="open",
                entry_dt=trade.dt,
                entry_price=trade.price,
                entry_shares=trade.shares,
                entry_amount=trade.amount,
                entry_fee=trade.fee,
                signal_uid=trade.signal_uid,
                signal_type=(getattr(signal, "type", "") if signal else "") or trade.reason,
                signal_dt=getattr(signal, "dt", None) if signal else None,
                signal_confirm_dt=getattr(signal, "dt_confirm", None) if signal else None,
            )
            current_buy = trade
        elif trade.side == "sell":
            if current is None or current_buy is None:
                issues.append(f"{trade.dt:%Y-%m-%d} 卖出没有对应的前置买入")
                continue
            if trade.shares != current.entry_shares:
                issues.append(
                    f"{trade.dt:%Y-%m-%d} 卖出 {trade.shares} 股与买入 "
                    f"{current.entry_shares} 股不一致")
            current.status = "closed"
            current.exit_dt = trade.dt
            current.exit_price = trade.price
            current.exit_shares = trade.shares
            current.exit_amount = trade.amount
            current.exit_fee = trade.fee
            current.exit_reason = trade.reason or "signal"
            current.exit_stop_price = trade.stop_price
            current.exit_peak_price = trade.peak_price
            current.pnl = trade.amount - trade.fee - current.entry_cost
            current.return_pct = (current.pnl / current.entry_cost
                                  if current.entry_cost > 0 else None)
            current.holding_days = max((trade.dt - current.entry_dt).days, 1)
            start = index_by_dt.get(current.entry_dt)
            end = index_by_dt.get(trade.dt)
            if start is not None and end is not None:
                current.holding_bars = max(end - start, 0)
            trips.append(current)
            current = None
            current_buy = None
        else:
            issues.append(f"{trade.dt:%Y-%m-%d} 未知成交方向：{trade.side}")

    if current is not None:
        if last_bar is not None:
            current.mark_price = float(last_bar.close)
            current.unrealized_pnl = (current.mark_price * current.entry_shares
                                      - current.entry_cost)
            current.return_pct = (current.unrealized_pnl / current.entry_cost
                                  if current.entry_cost > 0 else None)
            current.holding_days = max((last_bar.dt - current.entry_dt).days, 1)
            start = index_by_dt.get(current.entry_dt)
            end = index_by_dt.get(getattr(last_bar, "dt", None))
            if start is not None and end is not None:
                current.holding_bars = max(end - start, 0)
        trips.append(current)

    return trips, issues


@dataclass
class TradeAudit:
    """对账结果；``checks`` 中任一项 ``ok=False`` 即不能宣称验证通过。"""

    security_id: str
    bars: int
    fills: int
    buys: int
    sells: int
    closed: int
    open: int
    first_date: Optional[str]
    last_date: Optional[str]
    initial_cash: float
    final_equity: float
    cash: float
    open_shares: int
    open_cost: float
    open_market_value: float
    realized_pnl: float
    unrealized_pnl: float
    reported: Dict[str, Any]
    recomputed: Dict[str, Any]
    checks: List[Dict[str, Any]] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    round_trips: List[RoundTrip] = field(default_factory=list)
    rejections: Dict[str, Any] = field(default_factory=dict)
    signals: Dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(check.get("ok") for check in self.checks) and not self.issues

    def to_dict(self) -> dict:
        return {
            "security_id": self.security_id,
            "bars": self.bars,
            "fills": self.fills,
            "buys": self.buys,
            "sells": self.sells,
            "closed_round_trips": self.closed,
            "open_round_trips": self.open,
            "first_date": self.first_date,
            "last_date": self.last_date,
            "initial_cash": round(self.initial_cash, 4),
            "final_equity": round(self.final_equity, 4),
            "cash": round(self.cash, 4),
            "open_shares": self.open_shares,
            "open_cost": round(self.open_cost, 4),
            "open_market_value": round(self.open_market_value, 4),
            "realized_pnl": round(self.realized_pnl, 4),
            "unrealized_pnl": round(self.unrealized_pnl, 4),
            "reported_metrics": {key: _finite(value)
                                 for key, value in self.reported.items()},
            "recomputed_metrics": {key: _finite(value)
                                   for key, value in self.recomputed.items()},
            "checks": self.checks,
            "issues": self.issues,
            "passed": self.passed,
            "rejections": self.rejections,
            "signals": self.signals,
            "round_trips": [trip.to_dict() for trip in self.round_trips],
        }


def _check(name: str, expected: Any, actual: Any, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "expected": _finite(expected),
            "actual": _finite(actual), "detail": detail}


def _money_equal(left: float, right: float) -> bool:
    return abs(left - right) <= MONEY_TOLERANCE


def _ratio_equal(left: float, right: float) -> bool:
    if math.isinf(left) or math.isinf(right):
        return left == right
    return abs(left - right) <= RATIO_TOLERANCE


def audit_backtest(
    result: BacktestResult,
    bars: Sequence[Any],
    signals: Iterable[Any] = (),
    symbol: Optional[str] = None,
) -> TradeAudit:
    """生成逐笔台账并核对净值、现金、盈亏与绩效指标。"""
    signals = list(signals)
    trips, issues = build_ledger(result, bars, signals, symbol)
    closed = [trip for trip in trips if trip.status == "closed"]
    open_trips = [trip for trip in trips if trip.status == "open"]
    security_id = trips[0].security_id if trips else normalize_symbol(symbol or "")
    last_close = float(bars[-1].close) if bars else 0.0
    initial_cash = float(result.metrics.initial_equity)
    final_equity = float(result.equity[-1]) if result.equity else initial_cash
    cash = float(result.account.cash)
    open_shares = int(result.account.position.shares)
    open_cost = sum(trip.entry_cost for trip in open_trips)
    open_market_value = open_shares * last_close
    realized_pnl = sum(trip.pnl or 0.0 for trip in closed)
    unrealized_pnl = open_market_value - open_cost

    pnls = [trip.pnl or 0.0 for trip in closed]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    if gross_loss > 0:
        profit_factor = gross_win / gross_loss
    elif gross_win > 0:
        profit_factor = math.inf
    else:
        profit_factor = 0.0
    total_return = (final_equity / initial_cash - 1) if initial_cash > 0 else 0.0
    holdings = [trip.holding_days or 0 for trip in closed]
    recomputed = {
        "initial_equity": round(initial_cash, 4),
        "final_equity": round(final_equity, 4),
        "total_return": total_return,
        "max_drawdown": _max_drawdown(result.equity),
        "trade_count": len(closed),
        "win_rate": (len(wins) / len(pnls)) if pnls else 0.0,
        "profit_factor": profit_factor,
        "exposure_ratio": (sum(result.exposure) / len(result.exposure)
                           if result.exposure else 0.0),
        "avg_holding_days": (sum(holdings) / len(holdings)) if holdings else 0.0,
    }
    raw = result.metrics
    reported = raw.to_dict()

    cash_value = cash + open_market_value
    checks = [
        _check("cash_plus_position_equals_final_equity", final_equity, cash_value,
               _money_equal(final_equity, cash_value),
               "现金 + 期末持仓市值 是否等于最后一日净值"),
        _check("realized_plus_unrealized_equals_equity_change",
               final_equity - initial_cash, realized_pnl + unrealized_pnl,
               _money_equal(final_equity - initial_cash,
                            realized_pnl + unrealized_pnl),
               "已实现盈亏 + 未实现盈亏 是否等于权益变化"),
        _check("total_return", raw.total_return, total_return,
               _ratio_equal(raw.total_return, total_return),
               "用期末权益重算总收益"),
        _check("max_drawdown", raw.max_drawdown,
               recomputed["max_drawdown"],
               _ratio_equal(raw.max_drawdown, recomputed["max_drawdown"]),
               "用每日权益重算最大回撤"),
        _check("trade_count", raw.trade_count, len(closed),
               raw.trade_count == len(closed),
               "指标中的回合数是否等于已平仓回合数"),
        _check("win_rate", raw.win_rate, recomputed["win_rate"],
               _ratio_equal(raw.win_rate, recomputed["win_rate"]),
               "按逐笔净盈亏重算胜率"),
        _check("profit_factor", raw.profit_factor, profit_factor,
               _ratio_equal(raw.profit_factor, profit_factor),
               "按逐笔净盈亏重算盈亏比"),
        _check("exposure_ratio", raw.exposure_ratio,
               recomputed["exposure_ratio"],
               _ratio_equal(raw.exposure_ratio,
                            recomputed["exposure_ratio"]),
               "有持仓 bar 占比"),
        _check("avg_holding_days", raw.avg_holding_days,
               recomputed["avg_holding_days"],
               _ratio_equal(raw.avg_holding_days,
                            recomputed["avg_holding_days"]),
               "已平仓回合的平均自然日持仓"),
        _check("t_plus_one",
               "全部平仓日晚于买入日",
               "通过" if all(
                   (trip.exit_dt.date() > trip.entry_dt.date())
                   for trip in closed if trip.exit_dt) else "存在同日买卖",
               all((trip.exit_dt.date() > trip.entry_dt.date())
                   for trip in closed if trip.exit_dt),
               "T+1：买入当日不可卖"),
        _check("fees_positive", "所有成交费用 > 0",
               min((trade.fee for trade in result.trades), default=0.0),
               all(trade.fee > 0 for trade in result.trades),
               "佣金/印花税/过户费"),
        _check("fills_paired", "买入与卖出一一配对",
               "无配对问题" if not issues else f"{len(issues)} 项",
               not issues, "逐笔配对与成交额检查"),
    ]

    rejection_counts: Dict[str, int] = {}
    for rejection in result.rejections:
        reason = str(rejection.get("reason") or "unknown")
        rejection_counts[reason] = rejection_counts.get(reason, 0) + 1

    return TradeAudit(
        security_id=security_id,
        bars=len(bars),
        fills=len(result.trades),
        buys=sum(1 for trade in result.trades if trade.side == "buy"),
        sells=sum(1 for trade in result.trades if trade.side == "sell"),
        closed=len(closed),
        open=len(open_trips),
        first_date=(bars[0].dt.date().isoformat() if bars else None),
        last_date=(bars[-1].dt.date().isoformat() if bars else None),
        initial_cash=initial_cash,
        final_equity=final_equity,
        cash=cash,
        open_shares=open_shares,
        open_cost=open_cost,
        open_market_value=open_market_value,
        realized_pnl=realized_pnl,
        unrealized_pnl=unrealized_pnl,
        reported=reported,
        recomputed={
            **recomputed,
            "profit_factor": _finite(recomputed["profit_factor"]),
        },
        checks=checks,
        issues=issues,
        round_trips=trips,
        rejections={"count": len(result.rejections),
                    "by_reason": rejection_counts},
        signals={"total": len(signals),
                 "executed": len(result.signals_used)},
    )
