"""日线频率下的风控开关检验：H2（每日开仓上限）+ H3（盘中止损）。

目的：判断 60min 上出现的改善（H2）或无效（H3）是否为频率特有现象，
以及这些开关能否进入默认规格。

变体：
- base：现行 tuned_v1（无每日上限、收盘止损）
- cap2 / cap5：每日新开仓 ≤2 / ≤5
- stop_low：止损按 bar 最低价触发
- stop_low_cap5：两者组合

数据：`stock_day` 2020-01-02 ~ 2026-11-09，股票池与稳健性矩阵一致。
只读数据库；输出 ``dailyswitches_YYYYMMDD.json/.md``。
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

from run_robustness import BOARDS, END, STARTS, sample_codes, window  # noqa: E402

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)


def _cfg(**kw) -> PortfolioConfig:
    base = dict(
        max_positions=10, max_participation=0.05, impact_coef=0.10, trail_pct=0.08
    )
    base.update(kw)
    return PortfolioConfig(**base)


VARIANTS = {
    "base": lambda: _cfg(),
    "cap2": lambda: _cfg(max_daily_entries=2),
    "cap5": lambda: _cfg(max_daily_entries=5),
    "stop_low": lambda: _cfg(stop_on_low=True),
    "stop_low_fill": lambda: _cfg(stop_on_low=True, stop_fill="trigger"),
    "stop_low_cap5": lambda: _cfg(stop_on_low=True, max_daily_entries=5),
}


def main() -> None:
    loader = DailyBarLoader()
    cache: dict[str, list] = {}

    def get(sym: str):
        if sym not in cache:
            try:
                cache[sym] = loader.load(sym[-6:], "2020-01-02", END)
            except Exception:  # noqa: BLE001
                cache[sym] = []
        return cache[sym]

    cells: dict[str, dict] = {}
    engines: dict[tuple[str, str], ChanEngine] = {}

    for uname, board in BOARDS.items():
        codes = sample_codes(board)
        for sname, (_start, _is_end, oos_start) in STARTS.items():
            raw = {c: get(c) for c in codes}
            raw = {c: b for c, b in raw.items() if len(b) >= 900}
            key = f"{uname}-{sname}"
            eng = engines.setdefault(
                (oos_start, END), ChanEngine(ChanParams(zs_basis="bi"))
            )
            results = {}
            for sym, bars in raw.items():
                w = window(bars, oos_start, END)
                if len(w) < 120:
                    continue
                for i, b in enumerate(w):
                    b.idx = i
                results[sym] = eng.analyze(w)
            if not results:
                continue
            bench = equal_weight_benchmark(results)
            row = {
                "symbols": len(results),
                "bench_return": round(bench.total_return, 6),
                "variants": {},
            }
            for name, factory in VARIANTS.items():
                pr = run_portfolio(results, factory())
                row["variants"][name] = {
                    "return": round(pr.total_return, 6),
                    "mdd": round(pr.max_drawdown, 6),
                    "calmar": round(pr.calmar, 3) if pr.calmar != float("inf") else None,
                    "round_trips": len(pr.realized_pnls),
                    "excess": round(pr.total_return - bench.total_return, 6),
                }
            cells[key] = row
            print(
                f"{key}: bench={bench.total_return:+.2%} "
                + " ".join(
                    f"{n}={row['variants'][n]['return']:+.2%}" for n in VARIANTS
                ),
                flush=True,
            )
    loader.close()

    summary = {}
    for name in VARIANTS:
        rets = [c["variants"][name]["return"] for c in cells.values()]
        exc = [c["variants"][name]["excess"] for c in cells.values()]
        mdd = [c["variants"][name]["mdd"] for c in cells.values()]
        summary[name] = {
            "cells": len(rets),
            "return_min": round(min(rets), 6),
            "return_median": round(statistics.median(rets), 6),
            "excess_min": round(min(exc), 6),
            "excess_median": round(statistics.median(exc), 6),
            "beat_benchmark": sum(1 for e in exc if e > 0),
            "mdd_max": round(max(mdd), 6),
        }

    report = {
        "generated": date.today().isoformat(),
        "cells": cells,
        "summary": summary,
        "variants": list(VARIANTS),
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"dailyswitches_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"dailyswitches_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


LABELS = {
    "base": "基线（收盘止损，不限开仓）",
    "cap2": "每日≤2",
    "cap5": "每日≤5",
    "stop_low": "盘中止损（次日开盘成交）",
    "stop_low_fill": "盘中止损（按止损价成交）",
    "stop_low_cap5": "盘中止损 + 每日≤5",
}


def _md(rep: dict) -> str:
    lines = [
        "# 日线风控开关检验（H2 / H3）",
        "",
        f"- 生成：{rep['generated']}",
        "- 数据：`stock_day` 2020-01-02 ~ 2026-11-09（OOS 窗口）",
        "- 组合：10 仓、单笔≤成交额5%、冲击 0.10×参与率、移动止损 8%",
        "",
        "## 汇总",
        "",
        "| 变体 | 单元 | 收益中位 | 收益最小 | 超额中位 | 最小超额 | 跑赢基准 | 回撤最大 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in rep["variants"]:
        s = rep["summary"][name]
        lines.append(
            f"| {LABELS.get(name, name)} | {s['cells']} | {s['return_median']:.2%} | "
            f"{s['return_min']:.2%} | {s['excess_median']:+.2%} | {s['excess_min']:+.2%} | "
            f"{s['beat_benchmark']}/{s['cells']} | {s['mdd_max']:.2%} |"
        )
    lines += ["", "## 逐单元", "",
              "| 单元 | 标的 | 基准 | "
              + " | ".join(LABELS.get(n, n) for n in rep["variants"]) + " |",
              "|---|---|---|" + "---|" * len(rep["variants"])]
    for key, cell in rep["cells"].items():
        vals = " | ".join(
            f"{cell['variants'][n]['return']:.2%}" for n in rep["variants"]
        )
        lines.append(f"| {key} | {cell['symbols']} | {cell['bench_return']:.2%} | {vals} |")
    lines += ["", "> 日线结论用于判断开关能否进入默认规格；不构成策略有效性结论。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
