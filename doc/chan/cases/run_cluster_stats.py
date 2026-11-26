"""M3：按回合统计 + 月份聚类 bootstrap 置信区间（样本内 / 样本外分列）。

只读：不写数据库，只落 ``doc/chan/cases/cluster_stats_YYYYMMDD.{json,md}``。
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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.metrics import cluster_bootstrap_ci  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)
from QUANTAXIS.QAStrategy.chan.stream import (  # noqa: E402
    maybe_stream_results,
    output_suffix,
)

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2020-01-02"
IS_END = "2023-12-31"
OOS_START = "2024-01-01"
#: 预登记：最终判定集封存，只允许在闸门确认时使用一次
SEALED_START = "2025-11-14"


def round_trips(trades):
    """按标的配对买卖，返回 [(date, return_pct, pnl)]（含费用）。"""
    open_cost = defaultdict(float)
    open_shares = defaultdict(int)
    out = []
    for trade in trades:
        if trade.side == "buy":
            open_cost[trade.symbol] += trade.amount + trade.fee
            open_shares[trade.symbol] += trade.shares
            continue
        held = open_shares.get(trade.symbol, 0)
        if held <= 0:
            continue
        portion = trade.shares / held
        cost = open_cost[trade.symbol] * portion
        pnl = trade.amount - trade.fee - cost
        out.append(
            {
                "symbol": trade.symbol,
                "date": trade.dt.date(),
                "month": trade.dt.date().strftime("%Y-%m"),
                "return_pct": pnl / cost if cost > 0 else None,
                "pnl": pnl,
                "reason": trade.reason,
            }
        )
        open_cost[trade.symbol] -= cost
        open_shares[trade.symbol] -= trade.shares
    return out


def summarize(trips: list[dict]) -> dict:
    usable = [t for t in trips if t["return_pct"] is not None]
    if not usable:
        return {"status": "insufficient_samples"}
    returns = [t["return_pct"] for t in usable]
    months = [t["month"] for t in usable]
    win = cluster_bootstrap_ci(
        [1.0 if r > 0 else 0.0 for r in returns], months
    )
    mean = cluster_bootstrap_ci(returns, months)
    return {
        "status": "available",
        "trades": len(usable),
        "clusters": mean.get("clusters"),
        "win_rate": round(sum(1 for r in returns if r > 0) / len(returns), 4),
        "win_rate_ci": [win.get("ci_low"), win.get("ci_high")],
        "mean_return": round(sum(returns) / len(returns), 6),
        "mean_ci": [mean.get("ci_low"), mean.get("ci_high")],
        "profit_factor": round(
            sum(r for r in returns if r > 0) / abs(sum(r for r in returns if r <= 0)), 4
        ) if any(r <= 0 for r in returns) else None,
    }


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    results = {}
    for code in SYMBOLS:
        market = "SH" if code[0] in "56" else "SZ"
        bars = loader.load(code, START, end)
        if len(bars) < 250:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[f"{market}{code}"] = analyze(bars, trading_params())
    loader.close()

    results, _superseded = maybe_stream_results(results, trading_params())
    pf = run_portfolio(results, tuned_portfolio())
    trips = round_trips(pf.trades)
    in_sample = [t for t in trips if t["date"].isoformat() <= IS_END]
    oos = [t for t in trips if t["date"].isoformat() >= OOS_START]
    sealed = [t for t in trips if t["date"].isoformat() >= SEALED_START]
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": START,
            "end": end,
            "symbols": len(results),
            "is_end": IS_END,
            "oos_start": OOS_START,
            "sealed_start": SEALED_START,
        },
        "full": summarize(trips),
        "in_sample": summarize(in_sample),
        "out_of_sample": summarize(oos),
        "sealed_window_trades": len(sealed),
        "note": "封存窗口仅统计笔数，不参与任何参数或规则选择",
    }


def to_markdown(rep: dict) -> str:
    lines = [
        "# M3：回合统计与月份聚类 bootstrap",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['start']} ~ {rep['scope']['end']}，{rep['scope']['symbols']} 只",
        f"- 样本内 ≤ {rep['scope']['is_end']}；样本外 ≥ {rep['scope']['oos_start']}；封存 ≥ {rep['scope']['sealed_start']}",
        "",
        "| 区间 | 回合 | 月份簇 | 胜率 | 胜率 95% CI | 均值收益 | 均值 95% CI | 盈亏比 |",
        "| --- | ---: | ---: | ---: | --- | ---: | --- | ---: |",
    ]
    for name, key in (("全区间", "full"), ("样本内", "in_sample"), ("样本外", "out_of_sample")):
        item = rep[key]
        if item.get("status") != "available":
            lines.append(f"| {name} | 0 | — | — | — | — | — | — |")
            continue
        wl, wh = item["win_rate_ci"]
        ml, mh = item["mean_ci"]
        lines.append(
            f"| {name} | {item['trades']} | {item['clusters']} | {item['win_rate']:.2%} | "
            f"[{_pct(wl)}, {_pct(wh)}] | {item['mean_return']:+.2%} | "
            f"[{_pct(ml)}, {_pct(mh)}] | {item['profit_factor']} |"
        )
    lines += [
        "",
        f"- 封存窗口（≥{rep['scope']['sealed_start']}）回合数：{rep['sealed_window_trades']}（只计数，不参与选择）",
        f"- {rep['note']}",
        "",
    ]
    return "\n".join(lines)


def _pct(value) -> str:
    return "—" if value is None else f"{value:+.2%}"


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + output_suffix()
    (out / f"cluster_stats_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"cluster_stats_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
