"""组合层回测：共享资金池 + 最大并发持仓 + 组合净值。

与 :mod:`backtest` 的区别
-------------------------
- ``backtest`` 是**单标的**回测，每个标的独立 10 万本金；
- 本模块是**组合**回测：所有标的分用同一个现金池，受 ``max_positions`` 限制，
  卖出释放资金后可用于新的买入。

时序与约束
----------
- ``t`` 收盘出信号 → ``t+1`` 开盘成交；
- 先卖后买（卖出释放资金）；
- T+1：当日买入不可卖；
- 涨停不买、跌停不卖（跌停未成交的卖单顺延到下一交易日）；
- 每仓目标规模 = 当前权益 / ``max_positions``，受可用现金约束；
- 移动止损：收盘价从持仓期最高收盘回撤超过 ``trail_pct`` 时，次日开盘卖出。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as Date
from typing import Dict, List, Optional, Sequence, Tuple

from ...QAIndicator.chan.engine import ChanResult
from .broker import Trade
from .costs import FeeModel, limit_prices

def _blocked_at_limit(bar, direction: str, up: float, down: float, mode: str) -> bool:
    """涨跌停拒绝口径：open（现状）/ one_word（仅一字板）。"""
    if mode == "one_word":
        if float(bar.high) != float(bar.low):
            return False
    if direction == "buy":
        return bar.open >= up - 1e-9
    return bar.open <= down + 1e-9


__all__ = ["PortfolioConfig", "Holding", "PortfolioResult", "run_portfolio", "equal_weight_benchmark"]


@dataclass
class PortfolioConfig:
    initial_cash: float = 1_000_000.0
    max_positions: int = 10
    trail_pct: float = 0.08
    lot: int = 100
    fees: FeeModel = field(default_factory=FeeModel)
    buy_types: Tuple[str, ...] = ("B1", "B2", "B3")
    sell_types: Tuple[str, ...] = ("S1", "S2", "S3")
    # 容量与冲击成本：默认不限制；压力测试时设 max_participation=0.05, impact_coef=0.10
    max_participation: float = 1.0
    impact_coef: float = 0.0
    # 反事实检验：屏蔽这些买入信号 uid（用于“剔除最赚交易”敏感性分析）
    blocked_buy_uids: frozenset = frozenset()
    # 每日新开仓上限（0 = 不限制）
    max_daily_entries: int = 0
    # 止损触发价：False=收盘价（默认），True=bar 最低价
    stop_on_low: bool = False
    # 止损成交价：``open``（默认，次日开盘）或 ``trigger``（按触发价成交，跳空则按开盘）
    stop_fill: str = "open"
    # C-8.14 背驰失效离场：收盘跌破信号的 ``price_invalidate`` 时次日开盘卖出。
    # 默认关闭，确保既有基线与 uid 不变；开启后退出原因记为 ``invalidation``。
    use_invalidation: bool = False
    # B4 风控（默认关闭）
    #: 单标的预算上限（占总权益比例；0 = 不限制）
    max_symbol_weight: float = 0.0
    #: 组合回撤熔断（自峰值回撤 ≥ 该值后暂停开新仓；0 = 不限制）
    drawdown_stop: float = 0.0
    # B2 执行口径（默认保持现状）
    #: 停牌导致未成交的买单是否顺延（默认丢弃）
    carry_pending_buy: bool = False
    #: 顺延上限（交易日数）
    max_carry_days: int = 3
    #: 分批止盈（按浮盈触发，默认关闭；每笔持仓只触发一次）
    reduce_on_profit: bool = False
    profit_trigger: float = 0.15
    #: 涨跌停拒绝口径：``open``=开盘价触及即拒（现状）；``one_word``=仅一字板拒绝
    limit_mode: str = "open"
    # B1 第二步：结构出场——价格先离开 B 中枢上沿、收盘回落到 [ZD, ZG] 区间时
    # 次日开盘离场。默认关闭；退出原因记为 ``zs_retrace``。
    exit_on_zs_retrace: bool = False
    # 分批止盈：结构回落时不一次清仓，只卖出 ``reduce_fraction`` 比例，
    # 且每笔持仓只减仓一次（`Holding.reduced` 防重复）。默认关闭。
    reduce_on_zs_retrace: bool = False
    reduce_fraction: float = 0.5
    #: Wave 5：买单按信号强度（榜单分数的同源代理）排序执行，
    #: 消除结果对 ``results`` 字典插入顺序的依赖。默认关闭以保持旧基线。
    rank_weighting: bool = False


@dataclass
class Holding:
    shares: int
    cost: float  # 含费用总成本
    buy_date: Date
    peak: float
    entry_signal: str = ""
    entry_uid: str = ""
    #: 买入信号的失效价（C-8.14 背驰失效离场用）
    entry_invalidate: float = 0.0
    #: 买入信号所属中枢的上下沿（结构出场用）
    entry_zs_zg: float = 0.0
    entry_zs_zd: float = 0.0
    #: 是否已执行过分批减仓（防止同一持仓反复减仓）
    reduced: bool = False
    #: 是否已执行过浮盈减仓
    profit_reduced: bool = False


@dataclass
class PortfolioResult:
    dates: List[Date]
    equity: List[float]
    holdings_count: List[int]
    trades: List[Trade]
    realized_pnls: List[float]
    rejections: List[dict] = field(default_factory=list)

    @property
    def total_return(self) -> float:
        return self.equity[-1] / self.equity[0] - 1 if self.equity else 0.0

    @property
    def max_drawdown(self) -> float:
        peak, mdd = 0.0, 0.0
        for v in self.equity:
            peak = max(peak, v)
            if peak > 0:
                mdd = max(mdd, (peak - v) / peak)
        return mdd

    @property
    def calmar(self) -> float:
        mdd = self.max_drawdown
        return self.total_return / mdd if mdd > 0 else float("inf")

    def to_dict(self) -> dict:
        wins = [p for p in self.realized_pnls if p > 0]
        losses = [p for p in self.realized_pnls if p <= 0]
        gross_win = sum(wins)
        gross_loss = abs(sum(losses))
        return {
            "initial_equity": round(self.equity[0], 2),
            "final_equity": round(self.equity[-1], 2),
            "total_return": round(self.total_return, 6),
            "max_drawdown": round(self.max_drawdown, 6),
            "calmar": round(self.calmar, 3) if self.calmar != float("inf") else None,
            "round_trips": len(self.realized_pnls),
            "win_rate": round(len(wins) / len(self.realized_pnls), 4) if self.realized_pnls else 0.0,
            "profit_factor": round(gross_win / gross_loss, 3) if gross_loss > 0 else None,
            "avg_positions": round(sum(self.holdings_count) / max(len(self.holdings_count), 1), 2),
            "exposure_ratio": round(
                sum(1 for c in self.holdings_count if c > 0) / max(len(self.holdings_count), 1), 4
            ),
            "trades": len(self.trades),
            "rejections": len(self.rejections),
            # 退出原因分布（A2）：每笔卖出都必须有原因
            "exit_reason_counts": {
                reason: sum(
                    1 for t in self.trades
                    if t.side == "sell" and t.reason == reason
                )
                for reason in sorted({t.reason for t in self.trades if t.side == "sell"})
            },
        }


def _limit_ratio(symbol: str) -> float:
    code = symbol[-6:]
    if symbol.startswith("SH") and code.startswith("688"):
        return 0.20
    if symbol.startswith("SZ") and code.startswith(("300", "301")):
        return 0.20
    if symbol.startswith("BJ"):
        return 0.30
    return 0.10


def run_portfolio(
    results: Dict[str, ChanResult],
    cfg: PortfolioConfig | None = None,
) -> PortfolioResult:
    """组合回测（共享资金、并发上限、T+1、涨跌停、容量与冲击）。

    逐日撮合由 ``kernel.MatchState`` 统一实现，本函数只负责组装
    ``PortfolioResult``；``paper.simulate`` 复用同一内核，保证回测与
    模拟盘逐笔一致。
    """
    from .kernel import build_state

    if not results:
        raise ValueError("results 不能为空")
    state = build_state(results, cfg)
    for day in state.calendar:
        state.execute_day(day)

    return PortfolioResult(
        dates=state.dates,
        equity=state.equity,
        holdings_count=state.holdings_count,
        trades=state.trades,
        realized_pnls=state.realized_pnls,
        rejections=state.rejections,
    )


def equal_weight_benchmark(
    results: Dict[str, ChanResult],
    initial_cash: float = 1_000_000.0,
) -> PortfolioResult:
    """等权买入持有基准（同一日历）。"""
    series = {sym: {b.dt.date(): b for b in res.bars_raw} for sym, res in results.items()}
    calendar = sorted({d for m in series.values() for d in m})
    first = calendar[0]
    tradable = [s for s in results if first in series[s]]
    if not tradable:
        raise ValueError("首日无标的可交易")
    per = initial_cash / len(tradable)
    holdings = {s: per / series[s][first].open for s in tradable}
    cash = initial_cash - sum(holdings[s] * series[s][first].open for s in tradable)

    equity, counts = [], []
    last = {}
    for d in calendar:
        for s, m in series.items():
            if d in m:
                last[s] = m[d].close
        total = cash + sum(sh * last.get(s, 0.0) for s, sh in holdings.items())
        equity.append(round(total, 4))
        counts.append(len(holdings))
    return PortfolioResult(
        dates=calendar, equity=equity, holdings_count=counts, trades=[], realized_pnls=[]
    )
