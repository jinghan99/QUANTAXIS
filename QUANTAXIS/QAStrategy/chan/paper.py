"""D1：模拟盘日频下单计划（纯计算，不落库、不联网）。

职责边界
--------
- **本模块**：``simulate`` 用共享撮合内核（``kernel.MatchState``）跑逐日 dry-run，
  产出成交、净值、`run_id`/`digest`、末态委托与完整账户状态（供次日续跑）；
  ``plan_orders``/``apply_order_to_state`` 提供单日委托规划。
- **不做**：独立撮合实现（与回测共用 ``kernel``，避免两套规则漂移）。
- **不碰**：数据库、调度、HTTP。落库与调度属于 D3/D4。

与回测的一致性
--------------
计划规则与 :func:`QAStrategy.chan.portfolio.run_portfolio` 的第 3/5 步一一对应：
同一信号日、同一开关、同一持仓状态 → 同样的委托方向与原因。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional

from .portfolio import PortfolioConfig  # noqa: F401 - 撮合规则统一由 kernel 承担

__all__ = [
    "HoldingState",
    "PaperAccount",
    "plan_orders",
    "apply_order_to_state",
    "simulate",
    "config_fingerprint",
]


@dataclass
class HoldingState:
    """模拟盘持仓状态（与回测 ``Holding`` 字段对齐，便于 A/B 对照）。"""

    symbol: str
    shares: int
    cost: float
    buy_date: date
    peak: float
    entry_signal: str = ""
    entry_uid: str = ""
    entry_invalidate: float = 0.0
    entry_zs_zg: float = 0.0
    entry_zs_zd: float = 0.0
    reduced: bool = False


@dataclass
class PaperAccount:
    cash: float
    holdings: Dict[str, HoldingState] = field(default_factory=dict)

    def slots_left(self, max_positions: int) -> int:
        return max(int(max_positions) - len(self.holdings), 0)


def _signal_map(result, as_of: date) -> Dict[str, object]:
    """``dt_confirm == as_of`` 的信号（与回测同口径：收盘信号 → 次日开盘）。"""
    out: Dict[str, object] = {}
    for signal in getattr(result, "signals", []):
        confirmed = getattr(signal, "dt_confirm", None)
        if confirmed is not None and confirmed.date() == as_of:
            out.setdefault(str(getattr(signal, "type", "")), signal)
    return out


def _exit_reason(holding: HoldingState, close: float, cfg: PortfolioConfig) -> Optional[str]:
    """收盘后的出场判断（与 ``run_portfolio`` 第 3 步同序）。"""
    trailing = holding.peak * (1 - cfg.trail_pct)
    if close < trailing:
        return "trailing_stop"
    if cfg.use_invalidation and holding.entry_invalidate > 0 and close < holding.entry_invalidate:
        return "invalidation"
    zs_retrace = (
        holding.entry_zs_zg > 0
        and holding.entry_zs_zd > 0
        and holding.peak > holding.entry_zs_zg
        and holding.entry_zs_zd <= close <= holding.entry_zs_zg
    )
    if zs_retrace and cfg.reduce_on_zs_retrace and not holding.reduced:
        return "zs_retrace_reduce"
    if zs_retrace and cfg.exit_on_zs_retrace:
        return "zs_retrace"
    return None


def plan_orders(
    results: Iterable,
    account: PaperAccount,
    closes: Dict[str, float],
    as_of: date,
    cfg: Optional[PortfolioConfig] = None,
) -> List[dict]:
    """产出次日开盘委托计划：先卖后买。

    ``results``：每个标的的 ``ChanResult``（已按 ``as_of`` 截断计算）；
    ``closes``：``as_of`` 当日各标的收盘价（用于止损/失效/结构判断）。
    """
    cfg = cfg or PortfolioConfig()
    plans: List[dict] = []

    # 1) 卖出：信号离场 + 收盘触发的风控离场（T+1：当日买入不可卖）
    for symbol, holding in sorted(account.holdings.items()):
        if holding.buy_date >= as_of:
            continue
        close = closes.get(symbol)
        result = next((r for r in results if getattr(r, "symbol", "") == symbol), None)
        signals = _signal_map(result, as_of) if result is not None else {}
        reason = None
        for sig_type in cfg.sell_types:
            if sig_type in signals:
                reason = f"signal_{sig_type}"
                break
        if reason is None and close is not None:
            reason = _exit_reason(holding, float(close), cfg)
        if reason is None:
            continue
        fraction = cfg.reduce_fraction if reason == "zs_retrace_reduce" else 1.0
        plans.append(
            {
                "symbol": symbol,
                "side": "sell",
                "reason": reason,
                "fraction": fraction,
                "signal_type": reason.split("_", 1)[1] if reason.startswith("signal_") else "",
            }
        )

    # 2) 买入：当日确认的买点，未持仓、不超仓位上限
    held = set(account.holdings)
    for result in results:
        symbol = getattr(result, "symbol", "")
        if not symbol or symbol in held:
            continue
        if len(account.holdings) + sum(1 for p in plans if p["side"] == "buy") >= cfg.max_positions:
            continue
        signals = _signal_map(result, as_of)
        for sig_type in cfg.buy_types:
            signal = signals.get(sig_type)
            if signal is None:
                continue
            if getattr(signal, "uid", "") in cfg.blocked_buy_uids:
                break
            plans.append(
                {
                    "symbol": symbol,
                    "side": "buy",
                    "reason": sig_type,
                    "fraction": 1.0,
                    "signal_type": sig_type,
                    "uid": getattr(signal, "uid", ""),
                    "price_invalidate": float(getattr(signal, "price_invalidate", 0.0) or 0.0),
                }
            )
            break

    return plans


def apply_order_to_state(account: PaperAccount, order: dict, shares: int, price: float, fee: float) -> None:
    """把**已成交**的委托写回账户状态（供 dry-run 与实盘回报共用）。"""
    symbol = order["symbol"]
    if order["side"] == "buy":
        cost = shares * price + fee
        account.cash -= cost
        account.holdings[symbol] = HoldingState(
            symbol=symbol,
            shares=shares,
            cost=cost,
            buy_date=order.get("trade_date") or date.today(),
            peak=price,
            entry_signal=order.get("signal_type", ""),
            entry_uid=order.get("uid", ""),
            entry_invalidate=float(order.get("price_invalidate", 0.0) or 0.0),
            entry_zs_zg=float(order.get("zs_zg", 0.0) or 0.0),
            entry_zs_zd=float(order.get("zs_zd", 0.0) or 0.0),
        )
        return

    holding = account.holdings.get(symbol)
    if holding is None or shares <= 0:
        return
    account.cash += shares * price - fee
    holding.shares -= shares
    if holding.shares <= 0:
        del account.holdings[symbol]
    elif order.get("reason") == "zs_retrace_reduce":
        holding.reduced = True


def simulate(
    results: Iterable,
    cfg: Optional[PortfolioConfig] = None,
    start: Optional[date] = None,
    end: Optional[date] = None,
    run_id: Optional[str] = None,
    on_close=None,
    resume: Optional[dict] = None,
) -> dict:
    """D1 dry-run 撮合：从**空账户**开始逐日执行，产出成交与净值。

    撮合规则由 ``kernel.MatchState`` 统一实现（与
    :func:`QAStrategy.chan.portfolio.run_portfolio` 同一份代码）：
    涨跌停、整手、费用、参与率/冲击、T+1、移动止损、失效价、结构减仓。
    为便于对账，本函数只接受空账户起点与明确的日期窗口。
    """
    from .kernel import build_state

    cfg = cfg or PortfolioConfig()
    state = build_state(results, cfg, start=start, end=end, resume=resume)
    for day in state.calendar:
        snapshot = state.execute_day(day)
        if on_close is not None:
            on_close(
                day,
                {
                    "cash": snapshot["cash"],
                    "equity": snapshot["equity"],
                    "holdings": sorted(state.holdings),
                    "orders": [
                        {"symbol": o["symbol"], "side": o["side"], "reason": o["reason"]}
                        for o in snapshot["orders"]
                    ],
                },
            )
    trades = state.trades
    dates = state.dates
    equity = state.equity

    fingerprint = config_fingerprint(cfg)
    symbols = sorted(state.series)
    resolved_run_id = run_id or _derive_run_id(symbols, fingerprint)
    pending_orders = state.open_orders()
    return {
        "run_id": resolved_run_id,
        "config_fingerprint": fingerprint,
        "dates": dates,
        "equity": equity,
        "trades": trades,
        "rejections": state.rejections,
        "digest": _digest(dates, equity, trades),
        "pending_orders": pending_orders,
        # Wave 6：完整账户状态，供次日续跑（resume=）
        "account": state.account_state(),
    }


def _canonical(payload) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def config_fingerprint(cfg: PortfolioConfig) -> str:
    """D2：决策相关参数的稳定指纹（用于 ``run_id`` 与复跑比对）。"""
    payload = {
        "initial_cash": round(float(cfg.initial_cash), 6),
        "max_positions": int(cfg.max_positions),
        "trail_pct": round(float(cfg.trail_pct), 6),
        "lot": int(cfg.lot),
        "buy_types": list(cfg.buy_types),
        "sell_types": list(cfg.sell_types),
        "max_participation": round(float(cfg.max_participation), 6),
        "impact_coef": round(float(cfg.impact_coef), 6),
        "max_daily_entries": int(cfg.max_daily_entries),
        "stop_on_low": bool(cfg.stop_on_low),
        "stop_fill": str(cfg.stop_fill),
        "use_invalidation": bool(cfg.use_invalidation),
        "exit_on_zs_retrace": bool(cfg.exit_on_zs_retrace),
        "reduce_on_zs_retrace": bool(cfg.reduce_on_zs_retrace),
        "reduce_fraction": round(float(cfg.reduce_fraction), 6),
        "fees": {
            "commission_rate": round(float(cfg.fees.commission_rate), 8),
            "min_commission": round(float(cfg.fees.min_commission), 6),
            "stamp_rate": round(float(cfg.fees.stamp_rate), 8),
            "transfer_rate": round(float(cfg.fees.transfer_rate), 8),
            "slippage": round(float(cfg.fees.slippage), 8),
        },
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]


def _derive_run_id(symbols, fingerprint: str) -> str:
    """会话标识：只由「标的集合 + 决策参数」决定，与窗口无关。

    这样收盘作业与次日开盘确认落在同一目录；窗口变化只改变 ``digest``。
    """
    payload = {"symbols": sorted(symbols), "config": fingerprint}
    return "PAPER-" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]


def _digest(dates, equity, trades) -> str:
    """成交与净值的规范摘要：同输入同日重跑必须逐字节一致。"""
    payload = {
        "dates": [d.isoformat() for d in dates],
        "equity": [round(float(v), 4) for v in equity],
        "trades": [
            [
                t.dt.isoformat(sep=" "),
                t.side,
                t.symbol,
                int(t.shares),
                round(float(t.price), 6),
                round(float(t.amount), 4),
                round(float(t.fee), 4),
                t.reason,
                t.signal_uid,
            ]
            for t in trades
        ],
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
