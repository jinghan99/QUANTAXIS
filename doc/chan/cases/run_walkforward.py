"""Walk-forward 参数稳定性检验。

逐年用**之前的数据**选择止损与仓位参数，再在**下一年**做样本外检验：

- 参数网格：`trail_pct ∈ {0.05, 0.08, 0.12}` × `max_positions ∈ {5, 10, 20}`
- 选择标准：训练窗口 Calmar 最高（并列取收益高者）
- 检验：该年组合收益 vs 同年等权买入持有
- 汇总：逐年链式复利，与基准逐年链式复利对比

只读数据库；输出 ``walkforward_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
import math
import pathlib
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

from run_universe_validation import select_universe  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

TRAIN_START = "2020-01-02"
TEST_YEARS = [2022, 2023, 2024, 2025, 2026]
END = "2026-11-09"
GRID = [(t, m) for t in (0.05, 0.08, 0.12) for m in (5, 10, 20)]


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def cfg_of(trail: float, pos: int) -> PortfolioConfig:
    return PortfolioConfig(
        max_positions=pos, max_participation=0.05, impact_coef=0.10, trail_pct=trail
    )


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    raw = {}
    for sym in symbols:
        try:
            bars = loader.load(sym[-6:], TRAIN_START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(bars) >= 900:
            raw[sym] = bars
    loader.close()

    eng = ChanEngine(ChanParams(zs_basis="bi"))
    cache: dict[tuple[str, str], dict] = {}

    def results_for(s: str, e: str) -> dict:
        key = (s, e)
        if key in cache:
            return cache[key]
        out = {}
        for sym, bars in raw.items():
            w = window(bars, s, e)
            if len(w) < 120:
                continue
            for i, b in enumerate(w):
                b.idx = i
            out[sym] = eng.analyze(w)
        cache[key] = out
        return out

    rows = []
    chain = 1.0
    bench_chain = 1.0

    for year in TEST_YEARS:
        train_end = f"{year - 1}-12-31"
        test_start = f"{year}-01-01"
        test_end = f"{year}-12-31" if year < 2026 else END
        train = results_for(TRAIN_START, train_end)
        test = results_for(test_start, test_end)
        if not train or not test:
            continue

        best = None
        for trail, pos in GRID:
            pr = run_portfolio(train, cfg_of(trail, pos))
            calmar = pr.calmar if math.isfinite(pr.calmar) else 1e9
            key = (calmar, pr.total_return)
            if best is None or key > best[0]:
                best = (key, trail, pos, pr)

        _, trail, pos, train_pr = best
        test_pr = run_portfolio(test, cfg_of(trail, pos))
        bench = equal_weight_benchmark(test)

        chain *= 1 + test_pr.total_return
        bench_chain *= 1 + bench.total_return

        rows.append(
            {
                "year": year,
                "chosen_trail": trail,
                "chosen_positions": pos,
                "train_calmar": round(train_pr.calmar, 3)
                if math.isfinite(train_pr.calmar) else None,
                "train_return": round(train_pr.total_return, 6),
                "test_return": round(test_pr.total_return, 6),
                "test_mdd": round(test_pr.max_drawdown, 6),
                "benchmark": round(bench.total_return, 6),
                "excess": round(test_pr.total_return - bench.total_return, 6),
                "symbols": len(test),
            }
        )
        print(f"{year}: trail={trail} pos={pos} test={test_pr.total_return:.2%} "
              f"bench={bench.total_return:.2%}", flush=True)

    report = {
        "generated": date.today().isoformat(),
        "grid": {"trail": [0.05, 0.08, 0.12], "positions": [5, 10, 20]},
        "rows": rows,
        "summary": {
            "years": len(rows),
            "chained_return": round(chain - 1, 6),
            "chained_benchmark": round(bench_chain - 1, 6),
            "chained_excess": round(chain - bench_chain, 6),
            "years_beat": sum(1 for r in rows if r["excess"] > 0),
            "distinct_configs": len({(r["chosen_trail"], r["chosen_positions"]) for r in rows}),
        },
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"walkforward_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"walkforward_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# Walk-forward 参数稳定性",
        "",
        f"- 生成：{rep['generated']}",
        f"- 参数网格：trail {rep['grid']['trail']} × positions {rep['grid']['positions']}",
        "- 每年只用此前数据选参，再检验当年（样本外）",
        "",
        "| 年份 | 选中 trail | 选中仓位 | 训练 Calmar | 当年收益 | 当年回撤 | 基准 | 超额 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rep["rows"]:
        lines.append(
            f"| {r['year']} | {r['chosen_trail']} | {r['chosen_positions']} | "
            f"{r['train_calmar']} | {r['test_return']:.2%} | {r['test_mdd']:.2%} | "
            f"{r['benchmark']:.2%} | {r['excess']:+.2%} |"
        )
    s = rep["summary"]
    lines += [
        "",
        "## 汇总",
        "",
        f"- 链式收益：{s['chained_return']:.2%}，基准 {s['chained_benchmark']:.2%}",
        f"- 链式超额：{s['chained_excess']:+.2%}",
        f"- 跑赢基准年份：{s['years_beat']}/{s['years']}",
        f"- 选中的不同参数组合数：{s['distinct_configs']}（越多越说明选参不稳定）",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
