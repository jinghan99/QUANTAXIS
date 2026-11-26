"""G3+：尾部依赖检验——浮盈分批止盈参数化 A/B（232 只，月份聚类 bootstrap）。

只读：输出 ``doc/chan/cases/g3_tail_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
import types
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

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_cluster_stats import round_trips, summarize  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig, run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_portfolio  # noqa: E402

LISTED = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2021-01-01"
MIN_BARS = 250


def drop_top(trips, pct):
    usable = [t for t in trips if t["return_pct"] is not None]
    if not usable:
        return []
    ordered = sorted(usable, key=lambda t: t["return_pct"], reverse=True)
    k = max(1, math.ceil(len(ordered) * pct))
    keep = {id(t) for t in ordered[k:]}
    return [t for t in trips if id(t) in keep]


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = [(market_of(c), c) for c in LISTED]
    seen = set(pairs)
    db = loader.collection.database
    for row in db["stock_list_inactive_archive"].find({}, {"_id": 0, "market": 1, "code": 1}):
        pair = (str(row["market"]), str(row["code"]))
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    results = {}
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < MIN_BARS:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[symbol] = analyze(bars, trading_params())

    base = tuned_portfolio()

    def variant(**kwargs):
        return PortfolioConfig(**{**base.__dict__, **kwargs})

    variants = {
        "baseline": base,
        "profit_10": variant(reduce_on_profit=True, profit_trigger=0.10, reduce_fraction=0.5),
        "profit_15": variant(reduce_on_profit=True, profit_trigger=0.15, reduce_fraction=0.5),
        "profit_20": variant(reduce_on_profit=True, profit_trigger=0.20, reduce_fraction=0.5),
        "profit_15_f75": variant(reduce_on_profit=True, profit_trigger=0.15, reduce_fraction=0.75),
        "zs_reduce_50": variant(reduce_on_zs_retrace=True, reduce_fraction=0.5),
    }
    reports = {}
    for name, cfg in variants.items():
        pf = run_portfolio(results, cfg)
        trips = round_trips(pf.trades)
        reports[name] = {
            "metrics": {k: pf.to_dict()[k] for k in
                        ("total_return", "max_drawdown", "calmar", "round_trips",
                         "win_rate", "profit_factor")},
            "full": summarize(trips),
            "drop_top1": summarize(drop_top(trips, 0.01)),
            "drop_top5": summarize(drop_top(trips, 0.05)),
        }

    verdict = {}
    for name, item in reports.items():
        for label in ("full", "drop_top1", "drop_top5"):
            ci = item[label].get("mean_ci") or [None, None]
            verdict[f"{name}:{label}"] = bool(ci[0] is not None and ci[0] > 0)

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"start": START, "end": end, "symbols": len(results)},
        "reports": reports,
        "verdict_ci_lower_above_zero": verdict,
    }


def to_markdown(rep: dict) -> str:
    lines = [
        "# G3+ 尾部依赖检验：浮盈分批止盈 A/B",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['start']} ~ {rep['scope']['end']}，{rep['scope']['symbols']} 只",
        "",
        "| 配置 | 收益 | 回撤 | Calmar | 全样本 CI | 剔除 1% | 剔除 5% |",
        "| --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for name, item in rep["reports"].items():
        m = item["metrics"]
        cells = []
        for label in ("full", "drop_top1", "drop_top5"):
            cell = item[label]
            if cell.get("status") != "available":
                cells.append("—")
                continue
            low, high = cell["mean_ci"]
            cells.append(f"[{low:+.2%}, {high:+.2%}] {'✅' if low > 0 else '❌'}")
        lines.append(
            f"| {name} | {m['total_return']:+.2%} | {m['max_drawdown']:.2%} | "
            f"{m['calmar']} | {cells[0]} | {cells[1]} | {cells[2]} |"
        )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"g3_tail_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"g3_tail_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
