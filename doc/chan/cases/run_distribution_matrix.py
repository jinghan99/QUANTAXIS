"""稳健性矩阵 × 收益分布检验。

10 个单元（5 股票池 × 2 起点），逐单元：

1. 基线组合（10 仓、5% 参与率、0.10 冲击、8% 移动止损）；
2. 剔除最赚 1% / 5% 交易后反事实重跑；
3. 逐笔收益 bootstrap（估计跑赢基准概率）；
4. 股票池子抽样 bootstrap（估计跑赢基准概率）；
5. 年度拆分。

只读数据库；输出 ``distribution_matrix_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
import pathlib
import random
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

from run_robustness import BOARDS, CFG, STARTS, sample_codes  # noqa: E402
from run_distribution_tests import pct, round_trips, yearly  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

TRADE_BOOT = 1000
SYMBOL_BOOT = 50
SUBSET = 150


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def main() -> None:
    loader = DailyBarLoader()
    cache: dict[str, list] = {}

    def get(sym):
        if sym not in cache:
            try:
                cache[sym] = loader.load(sym[-6:], "2020-01-02", "2026-11-09")
            except Exception:  # noqa: BLE001
                cache[sym] = []
        return cache[sym]

    cells = {}
    for uname, board in BOARDS.items():
        codes = sample_codes(board)
        for sname, (_start, _is_end, oos_start) in STARTS.items():
            raw = {c: get(c) for c in codes}
            raw = {c: b for c, b in raw.items() if len(b) >= 900}
            eng = ChanEngine(ChanParams(zs_basis="bi"))
            results = {}
            for sym, bars in raw.items():
                w = window(bars, oos_start, "2026-11-09")
                if len(w) < 120:
                    continue
                for i, b in enumerate(w):
                    b.idx = i
                results[sym] = eng.analyze(w)
            if not results:
                continue

            bench = equal_weight_benchmark(results)
            base = run_portfolio(results, CFG)
            trips = round_trips(base)
            n = len(trips)
            total_pnl = sum(t[3] for t in trips)

            cell = {
                "symbols": len(results),
                "benchmark": round(bench.total_return, 6),
                "baseline": {
                    "return": round(base.total_return, 6),
                    "mdd": round(base.max_drawdown, 6),
                    "calmar": round(base.calmar, 3) if base.calmar != float("inf") else None,
                    "round_trips": n,
                },
                "concentration": {},
            }

            for label, frac in (("top1", 0.01), ("top5", 0.05)):
                k = max(1, int(round(n * frac))) if n else 0
                top = sorted(trips, key=lambda x: x[3], reverse=True)[:k]
                blocked = frozenset(t[0] for t in top if t[0])
                cfg = PortfolioConfig(
                    max_positions=CFG.max_positions,
                    max_participation=CFG.max_participation,
                    impact_coef=CFG.impact_coef,
                    trail_pct=CFG.trail_pct,
                    blocked_buy_uids=blocked,
                )
                pr = run_portfolio(results, cfg)
                cell["concentration"][label] = {
                    "k": k,
                    "pnl_share": round(sum(t[3] for t in top) / total_pnl, 4) if total_pnl else None,
                    "return": round(pr.total_return, 6),
                    "mdd": round(pr.max_drawdown, 6),
                    "calmar": round(pr.calmar, 3) if pr.calmar != float("inf") else None,
                    "excess": round(pr.total_return - bench.total_return, 6),
                }

            # 逐笔 bootstrap
            eq_by_date = dict(zip(base.dates, base.equity))
            rets = [t[3] / eq_by_date[t[1]] for t in trips
                    if eq_by_date.get(t[1]) and eq_by_date[t[1]] > 0]
            rnd = random.Random(42)
            sims = []
            if rets:
                for _ in range(TRADE_BOOT):
                    acc = 1.0
                    for _ in range(len(rets)):
                        acc *= 1 + rets[rnd.randrange(len(rets))]
                    sims.append(acc - 1)
            cell["trade_bootstrap"] = {
                "trades": len(rets),
                "median": round(statistics.median(sims), 6) if sims else None,
                "p05": round(pct(sims, 0.05), 6) if sims else None,
                "p_beat": round(sum(1 for x in sims if x > bench.total_return) / len(sims), 4)
                if sims else None,
            }

            # 股票池子抽样
            keys = list(results)
            rnd2 = random.Random(7)
            sub_ret, sub_exc = [], []
            for _ in range(SYMBOL_BOOT):
                pick = rnd2.sample(keys, min(SUBSET, len(keys)))
                sub = {k: results[k] for k in pick}
                pr = run_portfolio(sub, CFG)
                b = equal_weight_benchmark(sub)
                sub_ret.append(pr.total_return)
                sub_exc.append(pr.total_return - b.total_return)
            cell["symbol_bootstrap"] = {
                "draws": SYMBOL_BOOT,
                "median": round(statistics.median(sub_ret), 6),
                "p05": round(pct(sub_ret, 0.05), 6),
                "p_beat": round(sum(1 for x in sub_exc if x > 0) / len(sub_exc), 4),
            }

            cell["yearly"] = yearly(base)
            cells[f"{uname}_{sname}"] = cell
            print(f"{uname}_{sname} base={cell['baseline']['return']:.2f} "
                  f"top5={cell['concentration']['top5']['return']:.2f} "
                  f"p_beat={cell['symbol_bootstrap']['p_beat']:.2f}", flush=True)

    loader.close()

    top5 = [c["concentration"]["top5"] for c in cells.values()]
    summary = {
        "cells": len(cells),
        "top5_excess_min": round(min(t["excess"] for t in top5), 6),
        "top5_beats_benchmark": sum(1 for t in top5 if t["excess"] > 0),
        "top5_calmar_min": min(t["calmar"] for t in top5),
        "p_beat_min": min(c["symbol_bootstrap"]["p_beat"] for c in cells.values()),
        "years_positive_all": all(
            all(v > 0 for v in c["yearly"].values()) for c in cells.values()
        ),
    }

    report = {"generated": date.today().isoformat(), "cells": cells, "summary": summary}
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"distribution_matrix_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"distribution_matrix_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 稳健性矩阵 × 收益分布检验",
        "",
        f"- 生成：{rep['generated']}",
        "- 每个单元：基线、剔除最赚 1%/5%、逐笔 bootstrap、股票池子抽样、年度拆分",
        "",
        "| 单元 | 标的 | 基准 | 基线 | 剔除1% | 剔除5% | 剔除5%超额 | 剔除5%Calmar | 子抽样跑赢概率 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, c in rep["cells"].items():
        t1 = c["concentration"]["top1"]
        t5 = c["concentration"]["top5"]
        lines.append(
            f"| {name} | {c['symbols']} | {c['benchmark']:.1%} | "
            f"{c['baseline']['return']:.1%} | {t1['return']:.1%} | {t5['return']:.1%} | "
            f"{t5['excess']:+.1%} | {t5['calmar']} | {c['symbol_bootstrap']['p_beat']:.0%} |"
        )
    s = rep["summary"]
    lines += [
        "",
        "## 汇总",
        "",
        f"- 单元数：{s['cells']}",
        f"- 剔除前 5% 后仍跑赢基准：{s['top5_beats_benchmark']}/{s['cells']}",
        f"- 剔除前 5% 后的最小超额：{s['top5_excess_min']:+.1%}",
        f"- 剔除前 5% 后的最小 Calmar：{s['top5_calmar_min']}",
        f"- 子抽样跑赢基准概率最低值：{s['p_beat_min']:.0%}",
        f"- 所有单元每年均为正收益：{'是' if s['years_positive_all'] else '否'}",
        "",
        "## 年度拆分",
        "",
        "| 单元 | " + " | ".join(next(iter(rep['cells'].values()))["yearly"].keys()) + " |",
        "|---|" + "---|" * len(next(iter(rep['cells'].values()))["yearly"]),
    ]
    for name, c in rep["cells"].items():
        lines.append(f"| {name} | " + " | ".join(f"{v:.1%}" for v in c["yearly"].values()) + " |")
    lines += ["", "> 剔除为反事实检验（假定相应买入信号未触发），不是可执行策略。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
