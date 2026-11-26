"""共享撮合内核（Wave 6）：``portfolio.run_portfolio`` 与 ``paper.simulate`` 的唯一实现。

为什么合并
----------
两个入口此前各有一份逐日撮合代码，规则靠人工同步（费用、整手、涨跌停、
T+1、移动止损、失效价、结构减仓）。任何一边改动都可能让「回测」与
「模拟盘」产生漂移。这里把**逐日状态机**收敛到 ``MatchState.execute_day``：

```
第 1 步 卖出（含 T+1、跌停、部分成交、减仓）
第 2 步 买入（槽位/现金/持仓上限/涨停/停牌顺延/参与率与冲击）
第 3 步 收盘更新（最高价、移动止损、失效价、结构减仓）
第 4 步 记净值与持仓数
第 5 步 收盘信号 → 次日委托
```

两个调用方只保留差异部分：``portfolio`` 负责 ``PortfolioResult`` 组装，
``paper`` 负责 ``run_id``/``digest``/``on_close`` 快照与末态委托输出。

口径限制
--------
- 只做多、T+1、整手、次日开盘成交，不模拟盘中撮合；
- 涨跌停比例由 ``_limit_ratio`` 按代码前缀推断（ST 未单独区分）；
- 停牌日不生成 K 线，买单按 ``carry_pending_buy`` 决定丢弃或顺延。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

from .broker import Trade
from .costs import limit_prices
from .portfolio import Holding, PortfolioConfig, _blocked_at_limit, _limit_ratio

__all__ = ["MatchState", "build_state"]


@dataclass
class MatchState:
    """逐日撮合的全部可变状态。"""

    cfg: PortfolioConfig
    series: Dict[str, Dict[date, object]]
    signals: Dict[str, Dict[date, object]]
    zones: Dict[str, Dict[str, object]]
    signals_by_uid: Dict[str, Dict[str, object]]
    calendar: List[date]
    cash: float = 0.0
    holdings: Dict[str, Holding] = field(default_factory=dict)
    pending_sell: set = field(default_factory=set)
    pending_stop: Dict[str, float] = field(default_factory=dict)
    pending_sell_reason: Dict[str, str] = field(default_factory=dict)
    pending_buy: List[Tuple[str, object]] = field(default_factory=list)
    carry_counts: Dict[str, int] = field(default_factory=dict)
    pending_reduce: Dict[str, int] = field(default_factory=dict)
    last_close: Dict[str, float] = field(default_factory=dict)
    trades: List[Trade] = field(default_factory=list)
    rejections: List[dict] = field(default_factory=list)
    realized_pnls: List[float] = field(default_factory=list)
    dates: List[date] = field(default_factory=list)
    equity: List[float] = field(default_factory=list)
    holdings_count: List[int] = field(default_factory=list)

    # ------------------------------------------------------------------
    def execute_day(self, day: date) -> dict:
        """执行一个交易日，返回当日收盘快照（供 ``on_close``/台账使用）。"""
        cfg = self.cfg
        entries_today = 0
        self._settle_sells(day)
        slot, allow_buys = self._prepare_buys()
        entries_today += self._execute_buys(day, slot, allow_buys)
        self._update_marks(day)
        snapshot = self._record_equity(day)
        self._collect_signals(day)
        return {
            **snapshot,
            "entries": entries_today,
            "orders": self.open_orders(),
        }

    # ------------------------------------------------------------------
    def _settle_sells(self, day: date) -> None:
        cfg = self.cfg
        for sym in sorted(self.pending_sell):
            bar = self.series[sym].get(day)
            if bar is None:
                continue  # 停牌，顺延
            holding = self.holdings.get(sym)
            if holding is None:
                self.pending_sell.discard(sym)
                self.pending_sell_reason.pop(sym, None)
                continue
            if holding.buy_date >= day:
                continue  # T+1
            prev = self.last_close.get(sym, bar.open)
            up, down = limit_prices(prev, _limit_ratio(sym))
            if _blocked_at_limit(bar, "sell", up, down, cfg.limit_mode):
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "sell", "reason": "limit_down"}
                )
                continue
            fill = bar.open
            if cfg.stop_fill == "trigger" and sym in self.pending_stop:
                fill = min(bar.open, self.pending_stop[sym])
            price = cfg.fees.sell_price(fill)
            shares = holding.shares
            reduce_target = self.pending_reduce.get(sym)
            if reduce_target is not None:
                shares = min(holding.shares, max(reduce_target, 0))
            if cfg.max_participation < 1.0:
                if bar.amount <= 0:
                    shares = 0
                else:
                    cap = int(bar.amount * cfg.max_participation / price // cfg.lot) * cfg.lot
                    shares = min(shares, max(cap, 0))
            if shares <= 0:
                continue
            amount = price * shares
            participation = amount / bar.amount if bar.amount > 0 else 0.0
            price_eff = price * (1 - cfg.impact_coef * participation)
            amount = price_eff * shares
            fee = cfg.fees.sell_fee(amount)
            self.cash += amount - fee
            stop_price_value = self.pending_stop.get(sym)
            if shares < holding.shares:
                cost_part = holding.cost * shares / holding.shares
                holding.shares -= shares
                holding.cost -= cost_part
                self.realized_pnls.append(amount - fee - cost_part)
            else:
                self.realized_pnls.append(amount - fee - holding.cost)
                del self.holdings[sym]
                self.pending_sell.discard(sym)
            exit_reason = self.pending_sell_reason.get(sym, "signal")
            self.trades.append(
                Trade(
                    bar.dt,
                    "sell",
                    shares,
                    price_eff,
                    amount,
                    fee,
                    exit_reason,
                    holding.entry_uid,
                    sym,
                    stop_price=stop_price_value,
                    peak_price=holding.peak,
                )
            )
            if sym not in self.holdings:
                self.pending_sell_reason.pop(sym, None)
                self.pending_stop.pop(sym, None)
                self.pending_reduce.pop(sym, None)
            elif reduce_target is not None:
                # 减仓完成：标记，避免同一持仓反复触发
                if exit_reason == "profit_take_reduce":
                    holding.profit_reduced = True
                else:
                    holding.reduced = True
                self.pending_sell.discard(sym)
                self.pending_sell_reason.pop(sym, None)
                self.pending_stop.pop(sym, None)
                self.pending_reduce.pop(sym, None)

    # ------------------------------------------------------------------
    def _prepare_buys(self) -> Tuple[float, bool]:
        cfg = self.cfg
        equity_open = self.cash + sum(
            h.shares * self.last_close.get(s, h.cost / max(h.shares, 1))
            for s, h in self.holdings.items()
        )
        slot = equity_open / max(cfg.max_positions, 1)
        if cfg.max_symbol_weight > 0:
            slot = min(slot, equity_open * cfg.max_symbol_weight)
        allow_buys = True
        if cfg.drawdown_stop > 0:
            peak_equity = max(self.equity) if self.equity else equity_open
            drawdown = (peak_equity - equity_open) / peak_equity if peak_equity > 0 else 0.0
            allow_buys = drawdown < cfg.drawdown_stop
        if cfg.rank_weighting:
            # 强信号先占额度；同强度按代码稳定排序（不依赖 dict 顺序）
            self.pending_buy.sort(
                key=lambda item: (-float(getattr(item[1], "strength", 0.0) or 0.0), item[0])
            )
        return slot, allow_buys

    def _execute_buys(self, day: date, slot: float, allow_buys: bool) -> int:
        cfg = self.cfg
        entries_today = 0
        still_pending: List[Tuple[str, object]] = []
        for sym, sig in self.pending_buy:
            if not allow_buys:
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "drawdown_stop"}
                )
                continue
            if len(self.holdings) >= cfg.max_positions:
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "max_positions"}
                )
                continue
            if sym in self.holdings:
                continue
            if cfg.max_daily_entries and entries_today >= cfg.max_daily_entries:
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "daily_cap"}
                )
                continue
            bar = self.series[sym].get(day)
            if bar is None:
                attempts = self.carry_counts.get(sym, 0) + 1
                if cfg.carry_pending_buy and attempts <= cfg.max_carry_days:
                    self.carry_counts[sym] = attempts
                    still_pending.append((sym, sig))
                    continue
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "no_bar"}
                )
                continue
            prev = self.last_close.get(sym, bar.open)
            up, down = limit_prices(prev, _limit_ratio(sym))
            if _blocked_at_limit(bar, "buy", up, down, cfg.limit_mode):
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "limit_up"}
                )
                continue
            budget = min(self.cash, slot)
            price = cfg.fees.buy_price(bar.open)
            shares = int(budget // (price * cfg.lot)) * cfg.lot
            if cfg.max_participation < 1.0:
                if bar.amount <= 0:
                    shares = 0
                else:
                    cap = int(bar.amount * cfg.max_participation / price // cfg.lot) * cfg.lot
                    shares = min(shares, max(cap, 0))
            while shares > 0:
                amount = price * shares
                fee = cfg.fees.buy_fee(amount)
                if amount + fee <= self.cash + 1e-9:
                    break
                shares -= cfg.lot
            if shares <= 0:
                self.rejections.append(
                    {"dt": str(day), "symbol": sym, "side": "buy", "reason": "cash"}
                )
                continue
            amount = price * shares
            participation = amount / bar.amount if bar.amount > 0 else 0.0
            price_eff = price * (1 + cfg.impact_coef * participation)
            amount = price_eff * shares
            fee = cfg.fees.buy_fee(amount)
            if amount + fee > self.cash + 1e-9:
                continue
            self.cash -= amount + fee
            uid = getattr(sig, "uid", "")
            evidence = getattr(sig, "evidence", {}) or {}
            zs_uid = evidence.get("zs_uid")
            if not zs_uid and evidence.get("b1_uid"):
                # B2 的 evidence 只有 b1_uid：回溯父信号的中枢
                parent = self.signals_by_uid.get(sym, {}).get(str(evidence["b1_uid"]))
                parent_evidence = getattr(parent, "evidence", {}) or {}
                zs_uid = parent_evidence.get("zs_uid")
            zone = self.zones.get(sym, {}).get(zs_uid or "")
            self.holdings[sym] = Holding(
                shares,
                amount + fee,
                day,
                bar.close,
                getattr(sig, "type", ""),
                uid,
                float(getattr(sig, "price_invalidate", 0.0) or 0.0),
                float(getattr(zone, "zg", 0.0) or 0.0),
                float(getattr(zone, "zd", 0.0) or 0.0),
            )
            entries_today += 1
            self.trades.append(
                Trade(
                    bar.dt,
                    "buy",
                    shares,
                    price_eff,
                    amount,
                    fee,
                    getattr(sig, "type", ""),
                    uid,
                    sym,
                )
            )
        self.pending_buy = still_pending
        return entries_today

    # ------------------------------------------------------------------
    def _update_marks(self, day: date) -> None:
        cfg = self.cfg
        for sym, bar in self.series.items():
            if day in bar:
                self.last_close[sym] = bar[day].close
        for sym, holding in list(self.holdings.items()):
            bar = self.series[sym].get(day)
            if bar is None:
                continue
            holding.peak = max(holding.peak, bar.close)
            trigger = bar.low if cfg.stop_on_low else bar.close
            stop_price = holding.peak * (1 - cfg.trail_pct)
            zs_retrace = (
                holding.entry_zs_zg > 0
                and holding.entry_zs_zd > 0
                and holding.peak > holding.entry_zs_zg
                and holding.entry_zs_zd <= bar.close <= holding.entry_zs_zg
            )
            if trigger < stop_price:
                self.pending_sell.add(sym)
                self.pending_stop[sym] = stop_price
                self.pending_sell_reason.setdefault(sym, "trailing_stop")
            elif (
                cfg.use_invalidation
                and holding.entry_invalidate > 0
                and bar.close < holding.entry_invalidate
            ):
                self.pending_sell.add(sym)
                self.pending_sell_reason.setdefault(sym, "invalidation")
            elif (
                cfg.reduce_on_profit
                and not holding.profit_reduced
                and holding.shares > 0
                and bar.close >= (holding.cost / max(holding.shares, 1)) * (1 + cfg.profit_trigger)
            ):
                target = int(
                    holding.shares * max(0.0, min(cfg.reduce_fraction, 1.0)) // cfg.lot
                ) * cfg.lot
                self.pending_sell.add(sym)
                self.pending_sell_reason.setdefault(sym, "profit_take_reduce")
                self.pending_reduce[sym] = max(cfg.lot, min(target, holding.shares))
            elif cfg.reduce_on_zs_retrace and zs_retrace and not holding.reduced:
                target = int(
                    holding.shares * max(0.0, min(cfg.reduce_fraction, 1.0)) // cfg.lot
                ) * cfg.lot
                self.pending_sell.add(sym)
                self.pending_sell_reason.setdefault(sym, "zs_retrace_reduce")
                self.pending_reduce[sym] = max(cfg.lot, min(target, holding.shares))
            elif cfg.exit_on_zs_retrace and zs_retrace:
                self.pending_sell.add(sym)
                self.pending_sell_reason.setdefault(sym, "zs_retrace")

    # ------------------------------------------------------------------
    def _record_equity(self, day: date) -> dict:
        total = self.cash + sum(
            h.shares * self.last_close.get(s, h.cost / max(h.shares, 1))
            for s, h in self.holdings.items()
        )
        self.dates.append(day)
        self.equity.append(round(total, 4))
        self.holdings_count.append(len(self.holdings))
        return {
            "cash": self.cash,
            "equity": self.equity[-1],
            "holdings": len(self.holdings),
        }

    # ------------------------------------------------------------------
    def _collect_signals(self, day: date) -> None:
        cfg = self.cfg
        for sym, sig_map in self.signals.items():
            sig = sig_map.get(day)
            if sig is None:
                continue
            if getattr(sig, "type", "") in cfg.buy_types:
                if getattr(sig, "uid", "") in cfg.blocked_buy_uids:
                    continue
                if sym not in self.holdings and all(s != sym for s, _ in self.pending_buy):
                    self.pending_buy.append((sym, sig))
            elif getattr(sig, "type", "") in cfg.sell_types and sym in self.holdings:
                self.pending_sell.add(sym)
                self.pending_sell_reason.setdefault(
                    sym, f"signal_{getattr(sig, 'type', '')}"
                )

    # ------------------------------------------------------------------
    def account_state(self) -> dict:
        """完整账户状态（可 JSON 序列化，用于次日续跑）。"""
        return {
            "cash": round(self.cash, 4),
            "holdings": {
                sym: {
                    "shares": h.shares,
                    "cost": round(h.cost, 4),
                    "buy_date": h.buy_date.isoformat(),
                    "peak": round(h.peak, 4),
                    "entry_signal": h.entry_signal,
                    "entry_uid": h.entry_uid,
                    "entry_invalidate": round(h.entry_invalidate, 6),
                    "entry_zs_zg": round(h.entry_zs_zg, 6),
                    "entry_zs_zd": round(h.entry_zs_zd, 6),
                    "reduced": h.reduced,
                    "profit_reduced": h.profit_reduced,
                }
                for sym, h in sorted(self.holdings.items())
            },
            "pending_buy": [
                {"symbol": sym, "uid": getattr(sig, "uid", "")}
                for sym, sig in self.pending_buy
            ],
            "pending_sell": sorted(self.pending_sell),
            "pending_sell_reason": dict(self.pending_sell_reason),
            "pending_stop": {k: round(v, 6) for k, v in self.pending_stop.items()},
            "pending_reduce": dict(self.pending_reduce),
            "carry_counts": dict(self.carry_counts),
            "last_close": {k: round(v, 6) for k, v in sorted(self.last_close.items())},
        }

    # ------------------------------------------------------------------
    def restore(self, snapshot: dict) -> None:
        """从 ``account_state()`` 恢复状态（跨日续跑；缺字段按空处理并记录拒绝）。"""
        self.cash = float(snapshot.get("cash", self.cfg.initial_cash))
        for sym, item in (snapshot.get("holdings") or {}).items():
            self.holdings[sym] = Holding(
                shares=int(item["shares"]),
                cost=float(item["cost"]),
                buy_date=date.fromisoformat(item["buy_date"]),
                peak=float(item.get("peak", 0.0)),
                entry_signal=item.get("entry_signal", ""),
                entry_uid=item.get("entry_uid", ""),
                entry_invalidate=float(item.get("entry_invalidate", 0.0)),
                entry_zs_zg=float(item.get("entry_zs_zg", 0.0)),
                entry_zs_zd=float(item.get("entry_zs_zd", 0.0)),
                reduced=bool(item.get("reduced", False)),
                profit_reduced=bool(item.get("profit_reduced", False)),
            )
        missing = []
        for item in snapshot.get("pending_buy") or []:
            sym = item.get("symbol", "")
            sig = self.signals_by_uid.get(sym, {}).get(item.get("uid", ""))
            if sig is None:
                missing.append(sym)
                continue
            self.pending_buy.append((sym, sig))
        self.pending_sell = set(snapshot.get("pending_sell") or [])
        self.pending_sell_reason = dict(snapshot.get("pending_sell_reason") or {})
        self.pending_stop = {
            k: float(v) for k, v in (snapshot.get("pending_stop") or {}).items()
        }
        self.pending_reduce = {
            k: int(v) for k, v in (snapshot.get("pending_reduce") or {}).items()
        }
        self.carry_counts = {
            k: int(v) for k, v in (snapshot.get("carry_counts") or {}).items()
        }
        self.last_close = {
            k: float(v) for k, v in (snapshot.get("last_close") or {}).items()
        }
        if missing:
            self.rejections.append({
                "dt": "resume", "symbol": ",".join(sorted(set(missing))),
                "side": "buy", "reason": "resume_signal_missing",
            })

    # ------------------------------------------------------------------
    def open_orders(self) -> List[dict]:
        """当前未成交的次日委托（买单带信号类型与 uid）。"""
        return [
            {
                "symbol": sym,
                "side": "buy",
                "reason": getattr(sig, "type", ""),
                "signal_type": getattr(sig, "type", ""),
                "uid": getattr(sig, "uid", ""),
            }
            for sym, sig in self.pending_buy
        ] + [
            {
                "symbol": sym,
                "side": "sell",
                "reason": self.pending_sell_reason.get(sym, "signal"),
                "signal_type": "",
                "uid": "",
            }
            for sym in sorted(self.pending_sell)
        ]


def build_state(
    results,
    cfg: Optional[PortfolioConfig] = None,
    start: Optional[date] = None,
    end: Optional[date] = None,
    resume: Optional[dict] = None,
) -> MatchState:
    """把 ``ChanResult`` 集合转成撮合状态（可选日期窗口，窗口内无 bar 的标的被忽略）。

    ``resume`` 传入上一交易日的 ``account_state()`` 时，现金、持仓、未成交
    委托与移动止损状态会被恢复，用于跨日续跑（默认 None = 空账户）。
    """
    cfg = cfg or PortfolioConfig()
    items = list(results.values()) if isinstance(results, dict) else list(results)

    series: Dict[str, Dict[date, object]] = {}
    signals: Dict[str, Dict[date, object]] = {}
    zones: Dict[str, Dict[str, object]] = {}
    signals_by_uid: Dict[str, Dict[str, object]] = {}
    for res in items:
        bars = [
            b for b in res.bars_raw
            if (start is None or b.dt.date() >= start)
            and (end is None or b.dt.date() <= end)
        ]
        if not bars:
            continue
        symbol = res.symbol
        series[symbol] = {b.dt.date(): b for b in bars}
        zones[symbol] = {z.uid: z for z in getattr(res, "zs_list", [])}
        signals_by_uid[symbol] = {
            getattr(s, "uid", ""): s for s in getattr(res, "signals", [])
        }
        sig_map: Dict[date, object] = {}
        for s in getattr(res, "signals", []):
            if getattr(s, "dt_confirm", None) is None:
                continue
            sig_map.setdefault(s.dt_confirm.date(), s)
        signals[symbol] = sig_map

    calendar = sorted({d for m in series.values() for d in m})
    if not calendar:
        raise ValueError("无交易日")
    state = MatchState(
        cfg=cfg,
        series=series,
        signals=signals,
        zones=zones,
        signals_by_uid=signals_by_uid,
        calendar=calendar,
        cash=float(cfg.initial_cash),
    )
    if resume:
        state.restore(resume)
    return state


def empty_state(cfg: PortfolioConfig) -> MatchState:
    """空状态（仅用于测试装配）。"""
    return MatchState(
        cfg=cfg,
        series={},
        signals={},
        zones={},
        signals_by_uid={},
        calendar=[],
    )

__all__.append("empty_state")
