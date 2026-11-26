"""稳健性矩阵：分市场/板块 × 分起点，重复组合回测。

目的：检验组合策略的样本外优势是否依赖特定股票池或特定起始时间。

- 股票池：ALL / 沪主板(60) / 深主板(00) / 创业板(30) / 科创板(68)，各取 200 只等距抽样
- 起点：2020-01-01、2022-01-01
- 样本内/外：起点→次年年底为 IS，其后至 2026-11-09 为 OOS
- 组合参数：max_positions=10、单笔≤成交额5%、冲击 0.10×参与率、移动止损 8%

只读数据库；输出 ``robustness_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
import os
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

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

END = "2026-11-09"
BOARDS = {"ALL": None, "SH60": "60", "SZ00": "00", "CYB30": "30", "STAR68": "68"}
STARTS = {
    "2020": ("2020-01-02", "2022-12-31", "2023-01-01"),
    "2022": ("2022-01-04", "2023-12-31", "2024-01-01"),
}
N_PER = 200
CFG = PortfolioConfig(
    max_positions=10, max_participation=0.05, impact_coef=0.10, trail_pct=0.08
)


def sample_codes(board: str | None, n: int = N_PER) -> list[str]:
    loader = DailyBarLoader()
    try:
        rows = list(loader.collection.database["stock_list"].find(
            {}, {"_id": 0, "code": 1, "market": 1, "name": 1}
        ))
    finally:
        loader.close()
    codes = sorted(
        {
            f"{r['market']}{r['code']}"
            for r in rows
            if r["code"][:2] in ("60", "00", "30", "68")
            and (board is None or r["code"].startswith(board))
            and "ST" not in (r.get("name") or "").upper()
            and "退" not in (r.get("name") or "")
        }
    )
    step = max(1, len(codes) // n)
    return codes[::step][:n]


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def main() -> None:
    loader = DailyBarLoader()
    cache: dict[str, list] = {}

    def get(sym):
        if sym not in cache:
            try:
                cache[sym] = loader.load(sym[-6:], "2020-01-02", END)
            except Exception:  # noqa: BLE001
                cache[sym] = []
        return cache[sym]

    engines = {}
    report = {"generated": date.today().isoformat(), "cells": {}}

    for uname, board in BOARDS.items():
        codes = sample_codes(board)
        report["cells"][uname] = {"requested": len(codes), "starts": {}}
        for sname, (start, is_end, oos_start) in STARTS.items():
            raw = {c: get(c) for c in codes}
            raw = {c: b for c, b in raw.items() if len(b) >= 900}
            cell = {"symbols": len(raw)}
            for wname, (ws, we) in {
                "in_sample": (start, is_end),
                "out_of_sample": (oos_start, END),
            }.items():
                eng = engines.setdefault(
                    (ws, we), ChanEngine(ChanParams(zs_basis="bi"))
                )
                results = {}
                for sym, bars in raw.items():
                    w = window(bars, ws, we)
                    if len(w) < 120:
                        continue
                    for i, b in enumerate(w):
                        b.idx = i
                    results[sym] = eng.analyze(w)
                if not results:
                    cell[wname] = {}
                    continue
                pr = run_portfolio(results, CFG)
                bench = equal_weight_benchmark(results)
                cell[wname] = {
                    "symbols": len(results),
                    "return": round(pr.total_return, 6),
                    "mdd": round(pr.max_drawdown, 6),
                    "calmar": round(pr.calmar, 3) if pr.calmar != float("inf") else None,
                    "exposure": round(
                        sum(1 for c in pr.holdings_count if c > 0) / len(pr.holdings_count), 4
                    ),
                    "round_trips": len(pr.realized_pnls),
                    "bench_return": round(bench.total_return, 6),
                    "bench_mdd": round(bench.max_drawdown, 6),
                    "excess": round(pr.total_return - bench.total_return, 6),
                }
            report["cells"][uname]["starts"][sname] = cell

    loader.close()

    oos = [
        c["out_of_sample"]
        for u in report["cells"].values()
        for c in u["starts"].values()
        if c.get("out_of_sample")
    ]
    report["summary"] = {
        "cells": len(oos),
        "oos_return_min": round(min(c["return"] for c in oos), 6),
        "oos_return_median": round(statistics.median(c["return"] for c in oos), 6),
        "oos_return_max": round(max(c["return"] for c in oos), 6),
        "oos_excess_min": round(min(c["excess"] for c in oos), 6),
        "oos_beat_benchmark": sum(1 for c in oos if c["excess"] > 0),
        "oos_mdd_max": round(max(c["mdd"] for c in oos), 6),
    }

    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"robustness_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / f"robustness_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 稳健性矩阵（分市场 × 分起点）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 组合：max_positions=10，单笔≤成交额5%，冲击 0.10×参与率，移动止损 8%",
        "",
        "| 股票池 | 起点 | 窗口 | 标的 | 收益 | 回撤 | Calmar | 暴露 | 基准收益 | 超额 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for u, ub in rep["cells"].items():
        for s, cell in ub["starts"].items():
            for w in ("in_sample", "out_of_sample"):
                c = cell.get(w)
                if not c:
                    continue
                lines.append(
                    f"| {u} | {s} | {w} | {c['symbols']} | {c['return']:.2%} | {c['mdd']:.2%} | "
                    f"{c['calmar']} | {c['exposure']:.1%} | {c['bench_return']:.2%} | "
                    f"{c['excess']:+.2%} |"
                )
    s = rep["summary"]
    lines += [
        "",
        "## 样本外稳定性",
        "",
        f"- 单元数：{s['cells']}",
        f"- 收益区间：{s['oos_return_min']:.2%} ~ {s['oos_return_max']:.2%}"
        f"（中位 {s['oos_return_median']:.2%}）",
        f"- 最小超额：{s['oos_excess_min']:+.2%}；跑赢基准 {s['oos_beat_benchmark']}/{s['cells']}",
        f"- 最大回撤（所有单元）：{s['oos_mdd_max']:.2%}",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
