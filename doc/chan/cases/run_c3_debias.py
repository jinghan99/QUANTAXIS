"""C3：去偏（加回退市代码）与容量（5% 参与率 + 0.10 冲击）联合检验。

回答的问题
----------
1. 把 ``stock_list_inactive_archive`` 里仍存有行情的退市/移出代码加回股票池后，
   回合均值收益的**月份聚类 bootstrap 95% 区间下界**是否仍 >0？
2. 叠加容量约束（单笔 ≤ 当日成交额 5%、冲击成本 0.10 × 参与率）后是否仍成立？
3. 再剔除最赚的 1% / 5% 回合后是否仍成立？

口径限制（必须随结果一起读）
--------------------------
- 退市标的的最后价格会被当作持仓估值保留，不结算退市损失 → 结果仍偏乐观；
- 归档代码无证券名称（``name=None``），只影响展示；
- 成分股为「当前样本 30 只 + 有行情的归档代码」，不是全市场。

只读：输出 ``doc/chan/cases/c3_debias_YYYYMMDD.{json,md}``。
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
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    run_portfolio,
)
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)
from QUANTAXIS.QAStrategy.chan.stream import (  # noqa: E402
    maybe_stream_results,
    output_suffix,
)

LISTED_SAMPLE = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2020-01-02"
MIN_BARS = 250


def drop_top(trips: list[dict], pct: float) -> list[dict]:
    """剔除收益最高的 ``pct`` 回合（至少 1 笔）。"""
    usable = [t for t in trips if t["return_pct"] is not None]
    if not usable:
        return []
    ordered = sorted(usable, key=lambda t: t["return_pct"], reverse=True)
    k = max(1, math.ceil(len(ordered) * pct))
    keep = set(id(t) for t in ordered[k:])
    return [t for t in trips if id(t) in keep]


def archived_symbols(loader) -> list[tuple[str, str]]:
    db = loader.collection.database
    rows = db["stock_list_inactive_archive"].find(
        {}, {"_id": 0, "market": 1, "code": 1}
    )
    return [(str(r["market"]), str(r["code"])) for r in rows if r.get("code")]


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()

    pairs = [(market_of(c), c) for c in LISTED_SAMPLE]
    arch = archived_symbols(loader)
    seen = set(pairs)
    for pair in arch:
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)

    batch = loader.load_batch(pairs, START, end)
    loader.close()

    results, skipped = {}, []
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < MIN_BARS:
            skipped.append(symbol)
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[symbol] = analyze(bars, trading_params())

    archived_used = [s for s in results if s not in {f"{market_of(c)}{c}" for c in LISTED_SAMPLE}]

    base = tuned_portfolio()

    def variant(**kwargs) -> PortfolioConfig:
        return PortfolioConfig(**{**base.__dict__, **kwargs})

    configs = {
        "no_capacity": PortfolioConfig(max_positions=10, trail_pct=0.08),
        "capacity_5pct": base,
        "reduce_50": variant(reduce_on_zs_retrace=True, reduce_fraction=0.5),
        "reduce_30": variant(reduce_on_zs_retrace=True, reduce_fraction=0.3),
    }
    results, superseded = maybe_stream_results(results, trading_params())
    reports = {}
    for name, cfg in configs.items():
        pf = run_portfolio(results, cfg)
        trips = round_trips(pf.trades)
        reports[name] = {
            "metrics": {
                key: pf.to_dict()[key]
                for key in ("total_return", "max_drawdown", "calmar",
                            "round_trips", "win_rate", "profit_factor")
            },
            "rejections": len(pf.rejections),
            "rejection_reasons": {
                reason: sum(1 for r in pf.rejections if r.get("reason") == reason)
                for reason in sorted({r.get("reason") for r in pf.rejections})
            },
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
        "scope": {
            "start": START,
            "end": end,
            "listed_requested": len(LISTED_SAMPLE),
            "archived_requested": len(arch),
            "symbols_analyzed": len(results),
            "archived_used": len(archived_used),
            "skipped": len(skipped),
            "skipped_sample": skipped[:20],
        },
        "reports": reports,
        "persistence": {"mode": "incremental" if superseded is not None else "final",
                        "superseded_signals": sum(superseded.values()) if superseded else 0},
        "verdict_ci_lower_above_zero": verdict,
        "notes": [
            "退市标的最后价格继续估值，未结算退市损失 → 结果仍偏乐观",
            "归档代码无名称，不影响统计",
            "股票池 = 当前样本 30 只 + 有行情的归档代码，非全市场",
        ],
    }


def to_markdown(rep: dict) -> str:
    scope = rep["scope"]
    lines = [
        "# C3：去偏 + 容量 + 尾部剔除（月份聚类 bootstrap）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{scope['start']} ~ {scope['end']}",
        f"- 股票池：当前样本 {scope['listed_requested']} 只 + 归档 {scope['archived_requested']} 个代码，"
        f"实际可用 {scope['symbols_analyzed']} 只（其中归档 {scope['archived_used']} 只，跳过 {scope['skipped']}）",
        "",
    ]
    for name, item in rep["reports"].items():
        m = item["metrics"]
        lines += [
            f"## {name}",
            "",
            f"- 组合：收益 {m['total_return']:+.2%} / 回撤 {m['max_drawdown']:.2%} / "
            f"Calmar {m['calmar']} / 回合 {m['round_trips']} / 胜率 {m['win_rate']:.2%}",
            f"- 拒单 {item['rejections']}：{item['rejection_reasons']}",
            "",
            "| 口径 | 回合 | 月份簇 | 胜率 | 均值收益 | 均值 95% CI | 下界>0 |",
            "| --- | ---: | ---: | ---: | ---: | --- | --- |",
        ]
        for label, title in (("full", "全样本"), ("drop_top1", "剔除最赚 1%"),
                             ("drop_top5", "剔除最赚 5%")):
            cell = item[label]
            if cell.get("status") != "available":
                lines.append(f"| {title} | 0 | — | — | — | — | — |")
                continue
            low, high = cell["mean_ci"]
            lines.append(
                f"| {title} | {cell['trades']} | {cell['clusters']} | {cell['win_rate']:.2%} | "
                f"{cell['mean_return']:+.2%} | [{_pct(low)}, {_pct(high)}] | "
                f"{'✅' if low is not None and low > 0 else '❌'} |"
            )
        lines.append("")
    lines += ["## 结论判定", "", "| 组合 | 全样本 | 剔除 1% | 剔除 5% |", "| --- | --- | --- | --- |"]
    for name in rep["reports"]:
        row = [rep["verdict_ci_lower_above_zero"][f"{name}:{label}"] for label in ("full", "drop_top1", "drop_top5")]
        lines.append(f"| {name} | " + " | ".join("✅" if v else "❌" for v in row) + " |")
    lines += ["", "口径限制："] + [f"- {note}" for note in rep["notes"]] + [""]
    return "\n".join(lines)


def _pct(value) -> str:
    return "—" if value is None else f"{value:+.2%}"


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + output_suffix()
    (out / f"c3_debias_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"c3_debias_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
