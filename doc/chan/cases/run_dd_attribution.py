"""最大回撤归因（只读）。回答“8.89% 回撤由什么造成”。

做法
----
1. 与 ``run_obs_validation.py`` 同口径重跑组合（30 只、2021-01-01~2026-11-09）；
2. 从净值曲线定位最大回撤区间（峰 → 谷）；
3. 用成交流水重建每日持仓，把区间内逐日权益变动归因到标的；
4. 同时给出等权基准在同一区间的回撤，区分“市场 beta”与“策略自身”。

只读：不写数据库，只落 ``doc/chan/cases/dd_attribution_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import pathlib
import sys
import types
from collections import defaultdict
from datetime import date, datetime

ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules[_name] = _pkg

from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START, END = "2021-01-01", "2026-11-09"


def max_drawdown_window(dates, equity):
    peak = equity[0]
    peak_i = 0
    best = (0.0, 0, 0)
    for i, v in enumerate(equity):
        if v > peak:
            peak, peak_i = v, i
        dd = (peak - v) / peak if peak > 0 else 0.0
        if dd > best[0]:
            best = (dd, peak_i, i)
    depth, i0, i1 = best
    recovery = None
    if depth > 0:
        for j in range(i1 + 1, len(equity)):
            if equity[j] >= equity[i0]:
                recovery = j
                break
    return {
        "depth": round(depth, 6),
        "peak_date": dates[i0].isoformat(),
        "trough_date": dates[i1].isoformat(),
        "peak_equity": round(equity[i0], 2),
        "trough_equity": round(equity[i1], 2),
        "trading_days": i1 - i0,
        "recovery_date": dates[recovery].isoformat() if recovery is not None else None,
        "recovery_days": (recovery - i1) if recovery is not None else None,
        "peak_index": i0,
        "trough_index": i1,
    }


def position_ledger(trades):
    """按成交流水重建每日持仓（股数），用于归因。"""
    shares = defaultdict(int)
    ledger = []
    for t in trades:
        if t.side == "buy":
            shares[t.symbol] += t.shares
        else:
            shares[t.symbol] -= t.shares
        ledger.append((t.dt.date(), dict(shares)))
    return ledger


def attribute(results, portfolio, dd):
    """逐日权益归因：收盘持仓变动 + 当日成交的开盘价差（费用单列残差）。

    归因口径（与组合层一致：t 收盘信号、t+1 开盘成交）：
    - 继续持有：``shares × (close_t − close_{t−1})``
    - 当日卖出：``shares × (成交价 − close_{t−1})``
    - 当日买入：``shares × (close_t − 成交价)``
    """
    i0, i1 = dd["peak_index"], dd["trough_index"]
    dates = portfolio.dates
    close_map = {
        sym: {b.dt.date(): b.close for b in res.bars_raw}
        for sym, res in results.items()
    }

    shares = defaultdict(int)
    for t in portfolio.trades:
        if t.dt.date() < dates[i0]:
            shares[t.symbol] += t.shares if t.side == "buy" else -t.shares

    holdings_at_peak = {k: v for k, v in shares.items() if v > 0}
    by_day = {t.dt.date(): defaultdict(list) for t in portfolio.trades}
    for t in portfolio.trades:
        by_day[t.dt.date()][t.symbol].append(t)

    pnl_by_symbol = defaultdict(float)
    fee_total = 0.0
    daily = []
    for k in range(i0 + 1, i1 + 1):
        prev_d, d = dates[k - 1], dates[k]
        day_pnl = defaultdict(float)
        for sym, legs in by_day.get(d, {}).items():
            for t in legs:
                fee_total += t.fee
                if t.side == "sell":
                    day_pnl[sym] += t.shares * (t.price - close_map[sym].get(prev_d, t.price))
                    shares[sym] -= t.shares
                else:
                    day_pnl[sym] += t.shares * (close_map[sym].get(d, t.price) - t.price)
                    shares[sym] += t.shares
        for sym, sh in shares.items():
            if sh <= 0:
                continue
            p0, p1 = close_map[sym].get(prev_d), close_map[sym].get(d)
            if p0 is None or p1 is None:
                continue
            day_pnl[sym] += sh * (p1 - p0)
        for sym, v in day_pnl.items():
            pnl_by_symbol[sym] += v
        daily.append({
            "date": d.isoformat(),
            "pnl": round(sum(day_pnl.values()), 2),
            "equity": round(portfolio.equity[k], 2),
            "equity_change": round(portfolio.equity[k] - portfolio.equity[k - 1], 2),
            "positions": {s: v for s, v in shares.items() if v > 0},
        })

    ranked = sorted(pnl_by_symbol.items(), key=lambda kv: kv[1])
    total_pnl = sum(pnl_by_symbol.values())
    equity_change = portfolio.equity[i1] - portfolio.equity[i0]
    window_trades = [t for t in portfolio.trades if dates[i0] <= t.dt.date() <= dates[i1]]
    return {
        "window_trades": len(window_trades),
        "positions_at_peak": holdings_at_peak,
        "pnl_by_symbol": [
            {"symbol": s, "pnl": round(v, 2),
             "share_of_loss": round(v / total_pnl, 4) if total_pnl else None}
            for s, v in ranked[:10]
        ],
        "total_mark_to_market_pnl": round(total_pnl, 2),
        "equity_change": round(equity_change, 2),
        "fees_in_window": round(fee_total, 2),
        "residual_vs_equity": round(equity_change - total_pnl + fee_total, 2),
        "daily": daily,
        "closed_trades_in_window": [
            {"dt": t.dt.date().isoformat(), "side": t.side, "symbol": t.symbol,
             "shares": t.shares, "price": round(t.price, 4),
             "reason": t.reason, "uid": t.signal_uid}
            for t in window_trades
        ][:40],
    }


def main() -> dict:
    loader = DailyBarLoader()
    results, skipped = {}, {}
    for code in SYMBOLS:
        try:
            bars = loader.load(code, START, END)
        except DataUnavailable as exc:
            skipped[code] = str(exc)
            continue
        for i, b in enumerate(bars):
            b.idx = i
        res = analyze(bars, ChanParams())
        results[res.symbol] = res
    loader.close()

    cfg = PortfolioConfig()
    pf = run_portfolio(results, cfg)
    bench = equal_weight_benchmark(results, cfg.initial_cash)

    dd = max_drawdown_window(pf.dates, pf.equity)
    bench_dd = max_drawdown_window(bench.dates, bench.equity)
    attr = attribute(results, pf, dd)

    # 区间内基准涨跌（同区间等权）
    bmap = {d: v for d, v in zip(bench.dates, bench.equity)}
    bench_move = (
        bmap[pf.dates[dd["trough_index"]]] / bmap[pf.dates[dd["peak_index"]]] - 1
        if bmap else None
    )

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"window": [START, END], "symbols": len(results),
                  "skipped": skipped, "config": {
                      "max_positions": cfg.max_positions,
                      "trail_pct": cfg.trail_pct,
                      "initial_cash": cfg.initial_cash}},
        "drawdown": dd,
        "benchmark_drawdown": bench_dd,
        "benchmark_move_in_window": round(bench_move, 6) if bench_move is not None else None,
        "attribution": attr,
        "metrics": pf.to_dict(),
    }


def to_markdown(rep: dict) -> str:
    dd, attr = rep["drawdown"], rep["attribution"]
    lines = [
        "# 最大回撤归因",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['window'][0]} ~ {rep['scope']['window'][1]}，{rep['scope']['symbols']} 只",
        f"- 配置：最多 {rep['scope']['config']['max_positions']} 仓、移动止损 {rep['scope']['config']['trail_pct']:.0%}、初始资金 {rep['scope']['config']['initial_cash']:,.0f}",
        "",
        "## 回撤本身",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 深度 | {dd['depth']:.2%} |",
        f"| 峰值日 | {dd['peak_date']}（{dd['peak_equity']:,.2f}） |",
        f"| 谷底日 | {dd['trough_date']}（{dd['trough_equity']:,.2f}） |",
        f"| 峰值→谷底 | {dd['trading_days']} 个交易日 |",
        f"| 修复日 | {dd['recovery_date'] or '区间内未修复'} |",
        f"| 同期等权基准 | {rep['benchmark_move_in_window']:+.2%} |",
        "",
        "## 标的贡献（区间内逐日盯市盈亏，按亏损排序）",
        "",
        "| 标的 | 盈亏 | 占总变动比例 |",
        "| --- | ---: | ---: |",
    ]
    for item in attr["pnl_by_symbol"]:
        share = "—" if item["share_of_loss"] is None else f"{item['share_of_loss']:.1%}"
        lines.append(f"| {item['symbol']} | {item['pnl']:,.2f} | {share} |")
    lines += [
        "",
        f"- 区间净值变动：{attr['equity_change']:,.2f}",
        f"- 归因合计（盯市+成交价差）：{attr['total_mark_to_market_pnl']:,.2f}",
        f"- 区间费用：{attr['fees_in_window']:,.2f}",
        f"- 残差（净值变动 − 归因 + 费用）：{attr['residual_vs_equity']:,.2f}",
        f"- 峰时持仓：{', '.join(f'{k}×{v}' for k, v in attr['positions_at_peak'].items()) or '—'}",
        f"- 区间成交笔数：{attr['window_trades']}（组合层卖出 reason 统一为 `signal`，无法区分止损/信号离场）",
        "",
        "## 区间内成交",
        "",
        "| 日期 | 方向 | 标的 | 股数 | 价格 | reason |",
        "| --- | --- | --- | ---: | ---: | --- |",
    ]
    for t in attr["closed_trades_in_window"]:
        lines.append(
            f"| {t['dt']} | {t['side']} | {t['symbol']} | {t['shares']} | {t['price']:.2f} | {t['reason']} |"
        )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"dd_attribution_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"dd_attribution_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
