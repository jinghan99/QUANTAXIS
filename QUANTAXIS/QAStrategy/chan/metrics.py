"""绩效统计。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence

from .broker import Trade

__all__ = [
    "Metrics",
    "compute_metrics",
    "cluster_bootstrap_ci",
    "reconcile_portfolio",
    "daily_returns",
    "monthly_block_bootstrap",
    "holm_bonferroni",
    "information_ratio",
    "geometric_annualized",
    "bootstrap_sharpe",
    "bootstrap_max_drawdown",
]


@dataclass
class Metrics:
    initial_equity: float
    final_equity: float
    total_return: float
    annual_return: float
    max_drawdown: float
    trade_count: int
    win_rate: float
    profit_factor: float
    exposure_ratio: float
    avg_holding_days: float

    def to_dict(self) -> dict:
        return {
            "initial_equity": round(self.initial_equity, 2),
            "final_equity": round(self.final_equity, 2),
            "total_return": round(self.total_return, 6),
            "annual_return": round(self.annual_return, 6),
            "max_drawdown": round(self.max_drawdown, 6),
            "trade_count": self.trade_count,
            "win_rate": round(self.win_rate, 6),
            "profit_factor": round(self.profit_factor, 6),
            "exposure_ratio": round(self.exposure_ratio, 6),
            "avg_holding_days": round(self.avg_holding_days, 2),
        }


def _max_drawdown(equity: Sequence[float]) -> float:
    peak = equity[0]
    mdd = 0.0
    for v in equity:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd


def compute_metrics(
    equity: Sequence[float],
    exposure: Sequence[int],
    trades: Sequence[Trade],
    periods_per_year: int = 252,
) -> Metrics:
    if not equity:
        raise ValueError("equity 不能为空")

    initial, final = equity[0], equity[-1]
    total = final / initial - 1.0 if initial > 0 else 0.0
    n = max(len(equity), 1)
    annual = (1 + total) ** (periods_per_year / n) - 1 if total > -1 else -1.0

    # 逐笔盈亏（单标的、一次一仓）
    entry_cost = 0.0
    entry_dt = None
    pnls: List[float] = []
    hold_days: List[int] = []
    for t in trades:
        if t.side == "buy":
            entry_cost = t.amount + t.fee
            entry_dt = t.dt
        else:
            pnl = t.amount - t.fee - entry_cost
            pnls.append(pnl)
            if entry_dt is not None:
                hold_days.append(max((t.dt - entry_dt).days, 1))
            entry_cost = 0.0

    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))

    return Metrics(
        initial_equity=initial,
        final_equity=final,
        total_return=total,
        annual_return=annual,
        max_drawdown=_max_drawdown(equity),
        trade_count=len(pnls),
        win_rate=(len(wins) / len(pnls)) if pnls else 0.0,
        profit_factor=(gross_win / gross_loss) if gross_loss > 0 else float("inf") if gross_win > 0 else 0.0,
        exposure_ratio=(sum(exposure) / n) if exposure else 0.0,
        avg_holding_days=(sum(hold_days) / len(hold_days)) if hold_days else 0.0,
    )


def cluster_bootstrap_ci(
    values: Sequence[float],
    clusters: Sequence,
    statistic=None,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 20261114,
) -> dict:
    """M3：按簇重抽样的 bootstrap 置信区间。

    「簇」= 同一月份或同一标的的样本集合；重抽样以簇为单位，
    避免把高度相关的样本当成独立观测（现有 iid bootstrap 会低估区间）。

    ``statistic`` 默认取均值；返回值包含点估计、百分位区间与簇数量。
    样本不足（簇 <5 或样本 <10）时返回 ``insufficient_samples``。
    """
    import random

    if statistic is None:
        def statistic(sample):  # noqa: ANN001
            return sum(sample) / len(sample)

    pairs = [
        (float(v), c) for v, c in zip(values, clusters) if v is not None
    ]
    if len(pairs) < 10:
        return {"status": "insufficient_samples", "samples": len(pairs), "clusters": 0}

    grouped = {}
    for value, cluster in pairs:
        grouped.setdefault(cluster, []).append(value)
    if len(grouped) < 5:
        return {
            "status": "insufficient_samples",
            "samples": len(pairs),
            "clusters": len(grouped),
        }

    keys = list(grouped)
    point = statistic([v for v, _ in pairs])
    rng = random.Random(seed)
    draws = []
    for _ in range(n_boot):
        sample = []
        for _ in keys:
            sample.extend(grouped[keys[rng.randrange(len(keys))]])
        draws.append(statistic(sample))
    draws.sort()
    lower = draws[int((alpha / 2) * len(draws))]
    upper = draws[int((1 - alpha / 2) * len(draws)) - 1]
    return {
        "status": "available",
        "samples": len(pairs),
        "clusters": len(grouped),
        "point": round(point, 8),
        "ci_low": round(lower, 8),
        "ci_high": round(upper, 8),
        "alpha": alpha,
        "n_boot": n_boot,
        "method": "cluster_bootstrap_percentile",
    }


def reconcile_portfolio(
    dates: Sequence,
    equity: Sequence[float],
    trades: Sequence[Trade],
    bars_by_symbol: Mapping[str, Sequence],
) -> dict:
    """A4：把逐日净值变动拆成「盯市 + 成交价差 − 费用 + 残差」。

    口径与 :func:`portfolio.run_portfolio` 完全一致：

    - 期初持仓按 **上一已知收盘** 估值；
    - 当日买入：``股数 × (当日收盘 − 成交价)``；
    - 当日卖出：``股数 × (成交价 − 上一已知收盘)``；
    - 停牌日沿用最后已知收盘（与组合层 ``last_close`` 相同），因此不会产生伪残差。

    残差 = 净值变动 − (盯市 + 成交价差 − 费用)；理想值为 0，
    非零只应来自组合层的取整（``equity`` 保留 4 位小数）。
    """
    close_map: Dict[str, Dict[object, float]] = {
        sym: {bar.dt.date(): bar.close for bar in bars}
        for sym, bars in bars_by_symbol.items()
    }
    by_day: Dict[object, List[Trade]] = defaultdict(list)
    for trade in trades:
        by_day[trade.dt.date()].append(trade)

    last_close: Dict[str, float] = {}
    shares: Dict[str, int] = defaultdict(int)
    mark_total = gap_total = fee_total = 0.0
    by_symbol: Dict[str, float] = defaultdict(float)
    daily: List[dict] = []

    for index in range(1, len(dates)):
        day = dates[index]
        day_mark = day_gap = day_fee = 0.0
        held_before = dict(shares)
        sold: Dict[str, int] = defaultdict(int)

        for trade in by_day.get(day, []):
            day_fee += trade.fee
            if trade.side == "sell":
                previous = last_close.get(trade.symbol, trade.price)
                contribution = trade.shares * (trade.price - previous)
                day_gap += contribution
                by_symbol[trade.symbol] += contribution
                shares[trade.symbol] -= trade.shares
                sold[trade.symbol] += trade.shares
            else:
                closed = close_map.get(trade.symbol, {}).get(day)
                contribution = (
                    trade.shares * (closed - trade.price)
                    if closed is not None
                    else 0.0
                )
                day_gap += contribution
                by_symbol[trade.symbol] += contribution
                shares[trade.symbol] += trade.shares

        for symbol, held in held_before.items():
            remaining = held - sold.get(symbol, 0)
            if remaining <= 0:
                continue
            closed = close_map.get(symbol, {}).get(day)
            previous = last_close.get(symbol)
            if closed is None or previous is None:
                continue
            contribution = remaining * (closed - previous)
            day_mark += contribution
            by_symbol[symbol] += contribution

        for symbol, closes in close_map.items():
            if day in closes:
                last_close[symbol] = closes[day]

        change = equity[index] - equity[index - 1]
        explained = day_mark + day_gap - day_fee
        mark_total += day_mark
        gap_total += day_gap
        fee_total += day_fee
        daily.append(
            {
                "date": day.isoformat() if hasattr(day, "isoformat") else str(day),
                "equity_change": round(change, 6),
                "mark_to_market": round(day_mark, 6),
                "trade_gap": round(day_gap, 6),
                "fees": round(day_fee, 6),
                "residual": round(change - explained, 6),
            }
        )

    total_change = equity[-1] - equity[0] if equity else 0.0
    explained_total = mark_total + gap_total - fee_total
    residual = total_change - explained_total
    return {
        "total_equity_change": round(total_change, 6),
        "mark_to_market": round(mark_total, 6),
        "trade_gap": round(gap_total, 6),
        "fees": round(fee_total, 6),
        "residual": round(residual, 6),
        "residual_ratio": round(abs(residual) / abs(total_change), 8) if total_change else None,
        "max_abs_daily_residual": round(max((abs(d["residual"]) for d in daily), default=0.0), 6),
        "by_symbol": {
            symbol: round(value, 6)
            for symbol, value in sorted(by_symbol.items(), key=lambda kv: kv[1])
        },
        "daily": daily,
    }


def daily_returns(equity: Sequence[float]) -> List[float]:
    """日收益序列（首日不产生收益）。"""
    out = []
    for prev, cur in zip(equity, equity[1:]):
        out.append((cur / prev - 1) if prev > 0 else 0.0)
    return out


def monthly_block_bootstrap(
    dates: Sequence,
    values: Sequence[float],
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 20261115,
) -> dict:
    """月份块 bootstrap：按自然月重抽样，返回均值与其百分位区间。

    用于组合层日超额收益：同月内样本相关，按块抽样比 iid 更保守。
    """
    import random

    pairs = list(zip(dates, values))
    if len(pairs) < 20:
        return {"status": "insufficient_samples", "samples": len(pairs)}
    grouped = {}
    for day, value in pairs:
        key = day.strftime("%Y-%m")
        grouped.setdefault(key, []).append(value)
    if len(grouped) < 5:
        return {"status": "insufficient_samples", "samples": len(pairs),
                "months": len(grouped)}
    keys = list(grouped)
    point = sum(values) / len(values)
    rng = random.Random(seed)
    draws = []
    for _ in range(n_boot):
        sample = []
        for _ in keys:
            sample.extend(grouped[keys[rng.randrange(len(keys))]])
        draws.append(sum(sample) / len(sample))
    draws.sort()
    low = draws[int((alpha / 2) * len(draws))]
    high = draws[int((1 - alpha / 2) * len(draws)) - 1]
    # 单侧检验 H1: mean > 0；+1 平滑避免出现 p=0
    p_one_sided = (sum(1 for d in draws if d <= 0) + 1) / (len(draws) + 1)
    return {
        "status": "available",
        "samples": len(values),
        "months": len(grouped),
        "mean": round(point, 8),
        "p_one_sided": round(p_one_sided, 6),
        "ci_low": round(low, 8),
        "ci_high": round(high, 8),
        "annualized": round(point * 252, 6),
        "annualized_ci": [round(low * 252, 6), round(high * 252, 6)],
        "method": "monthly_block_bootstrap",
    }


def holm_bonferroni(pvalues: Sequence[float]) -> List[float]:
    """Holm-Bonferroni 校正后的 p 值（保持输入顺序）。"""
    items = sorted(enumerate(pvalues), key=lambda kv: kv[1])
    m = len(items)
    adjusted = [0.0] * m
    running = 0.0
    for rank, (index, p) in enumerate(items):
        value = min(1.0, max(running, (m - rank) * p))
        running = value
        adjusted[index] = value
    return adjusted


def information_ratio(excess: Sequence[float], periods: int = 252) -> dict:
    """年化超额 / 跟踪误差（日频序列，``periods`` 默认 252）。"""
    values = list(excess)
    n = len(values)
    if n < 20:
        return {"status": "insufficient_samples", "samples": n}
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    std = var ** 0.5
    if std <= 1e-12:
        return {"status": "degenerate", "samples": n, "mean": round(mean, 8)}
    return {
        "status": "available",
        "samples": n,
        "annualized_excess": round(mean * periods, 6),
        "annualized_vol": round(std * (periods ** 0.5), 6),
        "information_ratio": round(mean / std * (periods ** 0.5), 4),
        "t_stat": round(mean / (std / n ** 0.5), 4),
    }


def geometric_annualized(returns: Sequence[float], periods: int = 252) -> float | None:
    """几何年化收益（CAGR）。样本不足或累计为非正时返回 ``None``。"""
    values = list(returns)
    if len(values) < 20:
        return None
    growth = 1.0
    for value in values:
        growth *= 1.0 + value
    if growth <= 0:
        return None
    return growth ** (periods / len(values)) - 1.0

def _month_groups(dates: Sequence, values: Sequence[float]) -> dict:
    grouped: Dict[str, List[float]] = {}
    for day, value in zip(dates, values):
        grouped.setdefault(day.strftime("%Y-%m"), []).append(value)
    return grouped


def _resample_months(grouped: dict, n_boot: int, seed: int) -> List[List[float]]:
    import random

    keys = list(grouped)
    rng = random.Random(seed)
    draws = []
    for _ in range(n_boot):
        sample: List[float] = []
        for _ in keys:
            sample.extend(grouped[keys[rng.randrange(len(keys))]])
        draws.append(sample)
    return draws


def bootstrap_sharpe(
    dates: Sequence,
    values: Sequence[float],
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 20261115,
    periods: int = 252,
) -> dict:
    """月份块 bootstrap 的年化夏普区间（同月相关下更保守）。"""
    grouped = _month_groups(dates, values)
    if len(values) < 20 or len(grouped) < 5:
        return {"status": "insufficient_samples", "samples": len(values),
                "months": len(grouped)}

    def _sharpe(sample: List[float]):
        n = len(sample)
        mean = sum(sample) / n
        var = sum((v - mean) ** 2 for v in sample) / max(n - 1, 1)
        std = var ** 0.5
        if std <= 0:
            return None
        return mean / std * (periods ** 0.5)

    point = _sharpe(list(values))
    draws = sorted(
        d for d in (_sharpe(sample) for sample in _resample_months(grouped, n_boot, seed))
        if d is not None
    )
    if not draws:
        return {"status": "degenerate", "samples": len(values)}
    low = draws[int((alpha / 2) * len(draws))]
    high = draws[int((1 - alpha / 2) * len(draws)) - 1]
    return {
        "status": "available", "samples": len(values), "months": len(grouped),
        "sharpe": round(point, 4) if point is not None else None,
        "ci_low": round(low, 4), "ci_high": round(high, 4),
        "method": "monthly_block_bootstrap",
    }


def bootstrap_max_drawdown(
    dates: Sequence,
    values: Sequence[float],
    n_boot: int = 2000,
    seed: int = 20261115,
) -> dict:
    """月份块 bootstrap 的最大回撤分布（p50/p95/最差）。"""
    grouped = _month_groups(dates, values)
    if len(values) < 20 or len(grouped) < 5:
        return {"status": "insufficient_samples", "samples": len(values),
                "months": len(grouped)}

    def _mdd(sample: Sequence[float]):
        equity, peak, worst = 1.0, 1.0, 0.0
        for value in sample:
            equity *= 1.0 + value
            peak = max(peak, equity)
            if peak > 0:
                worst = max(worst, (peak - equity) / peak)
        return worst

    draws = sorted(_mdd(sample) for sample in _resample_months(grouped, n_boot, seed))
    return {
        "status": "available", "samples": len(values), "months": len(grouped),
        "observed": round(_mdd(list(values)), 6),
        "p50": round(draws[len(draws) // 2], 6),
        "p95": round(draws[int(0.95 * len(draws)) - 1], 6),
        "worst": round(draws[-1], 6),
        "method": "monthly_block_bootstrap",
    }
