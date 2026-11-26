"""股票池偏差审计（只读）+ 去偏对照。

两类偏差

1. **幸存者偏差**：回测股票池取自当前 ``stock_list``；已退市/被移出的标的被排除。
   库里正好有 ``stock_list_inactive_archive``（当前 TDX 列表里已消失的代码），
   且这些代码的 ``stock_day`` 历史仍在，因此可以量化，而非只能声明。
2. **上市时点偏差**：回测要求 ``len(bars) >= 900``，晚上市标的被结构性排除。

做法

- 审计：统计归档代码数量、是否有行情、最后交易日分布、上市时间分布；
- 对照：用「当前列表 + 归档代码」组成**扩展股票池**，在同一 OOS 窗口重跑组合，
  与基线股票池对比，量化偏差方向与量级。

已知口径限制：已退市标的的最后价格会被当作持仓估值一直保留（不停牌处理、
不结算退市损失），因此去偏结果仍偏乐观，只是比"直接剔除"更接近真实。

只读数据库；输出 ``bias_audit_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys
import types
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAData", "QUANTAXIS/QAData"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules[_name] = _pkg

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_robustness import END, sample_codes, window  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

OOS_START = "2023-01-01"
CFG = PortfolioConfig(
    max_positions=10, max_participation=0.05, impact_coef=0.10, trail_pct=0.08
)
SAMPLE_FIRST_DATE = 200


def main() -> None:
    loader = DailyBarLoader()
    col = loader.collection
    db = col.database

    listed = sorted({d["code"] for d in db["stock_list"].find({}, {"_id": 0, "code": 1})})
    archived = list(
        db["stock_list_inactive_archive"].find(
            {}, {"_id": 0, "market": 1, "code": 1, "security_id": 1}
        )
    )
    latest = loader.latest_trade_date()

    arch_rows = []
    for row in archived:
        doc = col.find_one(
            {"market": row["market"], "code": row["code"]},
            {"_id": 0, "date": 1},
            sort=[("date", -1)],
        )
        arch_rows.append(
            {
                "security_id": row["security_id"],
                "market": row["market"],
                "code": row["code"],
                "last_date": doc["date"] if doc else None,
                "has_data": bool(doc),
            }
        )
    with_data = [r for r in arch_rows if r["has_data"]]

    # 上市时点：抽样 n 只当前标的的首个交易日
    step = max(1, len(listed) // SAMPLE_FIRST_DATE)
    sampled = listed[::step][:SAMPLE_FIRST_DATE]
    first_dates = []
    for code in sampled:
        # 必须带 market：索引是 (market, code, date)，只用 code 会退化为全表扫描
        doc = col.find_one(
            {"market": market_of(code), "code": code}, {"_id": 0, "date": 1}, sort=[("date", 1)]
        )
        if doc:
            first_dates.append(str(doc["date"]))

    late = [d for d in first_dates if d > "2020-06-30"]
    exposure = len(with_data) / max(len(listed) + len(with_data), 1)

    print(
        f"listed={len(listed)} archived={len(archived)} with_data={len(with_data)} "
        f"exposure={exposure:.1%} late_listing={len(late)}/{len(first_dates)}",
        flush=True,
    )

    # ---------------- 去偏对照：同一 OOS 窗口 ----------------
    base_codes = sample_codes(None)
    extra_codes = sorted(
        {f"{r['market']}{r['code']}" for r in with_data if r["code"][:2] in ("60", "00", "30", "68")}
    )
    engine = ChanEngine(ChanParams(zs_basis="bi"))
    print(f"base_codes={len(base_codes)} archived_eligible={len(extra_codes)}", flush=True)

    def analyze(codes):
        out = {}
        for sym in codes:
            try:
                bars = loader.load(sym[-6:], "2020-01-02", END, market=sym[:2])
            except Exception:  # noqa: BLE001
                continue
            w = window(bars, OOS_START, END)
            if len(w) < 120:
                continue
            for i, b in enumerate(w):
                b.idx = i
            out[sym] = engine.analyze(w)
        return out

    baseline = analyze(base_codes)
    base_pr = run_portfolio(baseline, CFG)
    base_bench = equal_weight_benchmark(baseline)

    extended = dict(baseline)
    extended.update(analyze(extra_codes))
    ext_pr = run_portfolio(extended, CFG)
    ext_bench = equal_weight_benchmark(extended)
    loader.close()

    comparison = {
        "window": [OOS_START, END],
        "baseline": {
            "symbols": len(baseline),
            "return": round(base_pr.total_return, 6),
            "mdd": round(base_pr.max_drawdown, 6),
            "excess": round(base_pr.total_return - base_bench.total_return, 6),
        },
        "extended": {
            "symbols": len(extended),
            "added": len(extended) - len(baseline),
            "return": round(ext_pr.total_return, 6),
            "mdd": round(ext_pr.max_drawdown, 6),
            "excess": round(ext_pr.total_return - ext_bench.total_return, 6),
        },
    }
    comparison["return_delta"] = round(
        comparison["extended"]["return"] - comparison["baseline"]["return"], 6
    )
    comparison["excess_delta"] = round(
        comparison["extended"]["excess"] - comparison["baseline"]["excess"], 6
    )
    print(
        f"baseline={base_pr.total_return:.2%} extended={ext_pr.total_return:.2%} "
        f"delta={comparison['return_delta']:+.2%}",
        flush=True,
    )

    report = {
        "generated": date.today().isoformat(),
        "latest_date": latest,
        "listed": len(listed),
        "archived": len(archived),
        "archived_with_data": len(with_data),
        "survivorship_exposure": round(exposure, 4),
        "archived_last_date_stats": {
            "min": min((r["last_date"] for r in with_data), default=None),
            "median": statistics.median([r["last_date"] for r in with_data]) if with_data else None,
            "max": max((r["last_date"] for r in with_data), default=None),
        },
        "archived_samples": with_data[:12],
        "late_listing": {
            "sampled": len(first_dates),
            "after_2020_06_30": len(late),
            "share": round(len(late) / max(len(first_dates), 1), 4),
            "note": "len(bars)>=900 的过滤会结构性排除这些标的",
        },
        "debias_comparison": comparison,
        "caveats": [
            "退市标的按最后价格继续估值，未结算退市损失，去偏结果仍偏乐观",
            "归档集合只覆盖 TDX 当前列表之外的代码，可能不是完整历史退市清单",
        ],
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"bias_audit_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"bias_audit_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(comparison, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    c = rep["debias_comparison"]
    lines = [
        "# 股票池偏差审计（只读）",
        "",
        f"- 生成：{rep['generated']}；最新交易日：{rep['latest_date']}",
        f"- 当前 stock_list：**{rep['listed']}** 只",
        f"- `stock_list_inactive_archive`：**{rep['archived']}** 只，其中有行情 "
        f"**{rep['archived_with_data']}** 只",
        f"- 幸存者偏差暴露面：**{rep['survivorship_exposure']:.1%}**"
        f"（{rep['archived_with_data']} / {rep['listed'] + rep['archived_with_data']}）",
        "",
        "## 归档标的的最后交易日",
        "",
        f"- 最早 {rep['archived_last_date_stats']['min']}，"
        f"中位 {rep['archived_last_date_stats']['median']}，"
        f"最晚 {rep['archived_last_date_stats']['max']}",
        "",
        "| 标的 | 最后交易日 |",
        "|---|---|",
    ]
    for r in rep["archived_samples"]:
        lines.append(f"| {r['security_id']} | {r['last_date']} |")
    lines += [
        "",
        "## 上市时点偏差",
        "",
        f"- 抽样 {rep['late_listing']['sampled']} 只当前标的，"
        f"{rep['late_listing']['after_2020_06_30']} 只（{rep['late_listing']['share']:.1%}）"
        f"在 2020-06-30 之后才有数据",
        f"- {rep['late_listing']['note']}",
        "",
        "## 去偏对照（同窗口、同参数）",
        "",
        f"窗口：{c['window'][0]} ~ {c['window'][1]}；止损 8%、10 仓、5% 参与率、0.10 冲击",
        "",
        "| 股票池 | 标的 | 收益 | 回撤 | 超额 |",
        "|---|---|---|---|---|",
        f"| 基线（当前 stock_list） | {c['baseline']['symbols']} | "
        f"{c['baseline']['return']:.2%} | {c['baseline']['mdd']:.2%} | "
        f"{c['baseline']['excess']:+.2%} |",
        f"| 扩展（+ 归档代码） | {c['extended']['symbols']}（+{c['extended']['added']}） | "
        f"{c['extended']['return']:.2%} | {c['extended']['mdd']:.2%} | "
        f"{c['extended']['excess']:+.2%} |",
        "",
        f"**收益差 {c['return_delta']:+.2%}，超额差 {c['excess_delta']:+.2%}**",
        "",
        "## 口径限制",
        "",
    ]
    for caveat in rep["caveats"]:
        lines.append(f"- {caveat}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
