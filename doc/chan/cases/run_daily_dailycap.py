"""日线频率下的 H2（每日新开仓上限）敏感性检验。

H2 在 60min（2026-09~2026-11，2 个月）上把收益从 +0.57% 提到 +1.67%、
回撤 3.54%→2.95%。但 60min 样本极小，必须核对：

1. H2 在**日线**上是否同样改善（不损害原来的 10/10 稳健单元）；
2. 上限取 1/2/3/5 时的敏感性，判断是否为单点过拟合。

数据：`stock_day` 2020-01-02 ~ 2026-11-09；股票池与稳健性矩阵一致
（ALL / SH60 / SZ00 / CYB30 / STAR68 × 起点 2020 / 2022）。
只读数据库；输出 ``dailycap_YYYYMMDD.json/.md``。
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

CAPS = (0, 1, 2, 3, 5)


def make_cfg(cap: int) -> PortfolioConfig:
    return PortfolioConfig(
        max_positions=10,
        max_participation=0.05,
        impact_coef=0.10,
        trail_pct=0.08,
        max_daily_entries=cap,
    )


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
            for cap in CAPS:
                pr = run_portfolio(results, make_cfg(cap))
                row["variants"][str(cap)] = {
                    "return": round(pr.total_return, 6),
                    "mdd": round(pr.max_drawdown, 6),
                    "calmar": round(pr.calmar, 3) if pr.calmar != float("inf") else None,
                    "round_trips": len(pr.realized_pnls),
                    "win_rate": round(
                        sum(1 for p in pr.realized_pnls if p > 0) / len(pr.realized_pnls), 4
                    )
                    if pr.realized_pnls
                    else 0.0,
                    "excess": round(pr.total_return - bench.total_return, 6),
                }
            cells[key] = row
            print(f"{key}: bench={bench.total_return:+.2%} "
                  + " ".join(f"cap{c}={row['variants'][str(c)]['return']:+.2%}" for c in CAPS),
                  flush=True)
    loader.close()

    summary = {}
    for cap in CAPS:
        rets = [c["variants"][str(cap)]["return"] for c in cells.values()]
        exc = [c["variants"][str(cap)]["excess"] for c in cells.values()]
        mdd = [c["variants"][str(cap)]["mdd"] for c in cells.values()]
        summary[str(cap)] = {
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
        "caps": list(CAPS),
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"dailycap_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"dailycap_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 日线频率 H2（每日开仓上限）敏感性",
        "",
        f"- 生成：{rep['generated']}",
        "- 数据：`stock_day` 2020-01-02 ~ 2026-11-09（OOS 窗口）",
        "- 组合：10 仓、单笔≤成交额5%、冲击 0.10×参与率、移动止损 8%",
        "",
        "## 汇总（样本外单元）",
        "",
        "| 上限 | 单元 | 收益中位 | 收益最小 | 超额中位 | 最小超额 | 跑赢基准 | 回撤最大 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for cap in rep["caps"]:
        s = rep["summary"][str(cap)]
        label = "不限（基线）" if cap == 0 else f"每日≤{cap}"
        lines.append(
            f"| {label} | {s['cells']} | {s['return_median']:.2%} | {s['return_min']:.2%} | "
            f"{s['excess_median']:+.2%} | {s['excess_min']:+.2%} | "
            f"{s['beat_benchmark']}/{s['cells']} | {s['mdd_max']:.2%} |"
        )
    lines += ["", "## 逐单元", "", "| 单元 | 标的 | 基准 | "
              + " | ".join("不限" if c == 0 else f"≤{c}" for c in rep["caps"]) + " |",
              "|---|---|---|" + "---|" * len(rep["caps"])]
    for key, cell in rep["cells"].items():
        vals = " | ".join(
            f"{cell['variants'][str(c)]['return']:.2%}" for c in rep["caps"]
        )
        lines.append(f"| {key} | {cell['symbols']} | {cell['bench_return']:.2%} | {vals} |")
    lines += ["", "> 日线结论用于判断 H2 是否为通用风控项，能否进入规格；"
              "不能据此单独宣称策略有效。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
