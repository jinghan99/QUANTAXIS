"""组合收益的分布与显著性检验。

三项检验（均基于 2020+ 真实日线与组合回测）：

1. **交易集中度**：剔除最赚的 1% / 5% 交易后重跑（反事实），看超额是否依赖少数交易；
2. **Bootstrap**：对逐笔收益重抽样，估计收益分布与跑赢基准的概率；
   对股票池做无放回子抽样（150/200），重复组合回测；
3. **年度拆分**：逐年收益，判断是否由单一年份驱动。

只读数据库；输出 ``distribution_YYYYMMDD.json/.md``。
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

from run_universe_validation import select_universe  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

START, END = "2020-01-02", "2026-11-09"
OOS_START = "2024-01-01"
CFG = PortfolioConfig(
    max_positions=10, max_participation=0.05, impact_coef=0.10, trail_pct=0.08
)
TRADE_BOOT = 2000
SYMBOL_BOOT = 100
SUBSET = 150


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def round_trips(pr):
    """把成交流水配对为回合，返回 [(entry_uid, entry_dt, exit_dt, pnl)]。"""
    open_pos = {}
    out = []
    pnl_list = list(pr.realized_pnls)
    pnl_idx = 0
    for t in pr.trades:
        if t.side == "buy":
            open_pos.setdefault(t.dt.date(), []).append(t)
        else:
            pnl = pnl_list[pnl_idx] if pnl_idx < len(pnl_list) else 0.0
            pnl_idx += 1
            out.append((t.signal_uid, t.dt.date(), t.dt.date(), pnl))
    return out


def yearly(pr):
    out = {}
    prev = None
    for d, eq in zip(pr.dates, pr.equity):
        out.setdefault(d.year, []).append(eq)
    res = {}
    for y, vals in sorted(out.items()):
        base = prev if prev is not None else vals[0]
        res[str(y)] = round(vals[-1] / base - 1, 6) if base else 0.0
        prev = vals[-1]
    return res


def pct(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))]


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    raw = {}
    for sym in symbols:
        try:
            bars = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(bars) >= 1200:
            raw[sym] = bars
    loader.close()

    eng = ChanEngine(ChanParams(zs_basis="bi"))
    results = {}
    for sym, bars in raw.items():
        w = window(bars, OOS_START, END)
        if len(w) < 120:
            continue
        for i, b in enumerate(w):
            b.idx = i
        results[sym] = eng.analyze(w)

    bench = equal_weight_benchmark(results)
    base = run_portfolio(results, CFG)
    trips = round_trips(base)

    # 1) 交易集中度：剔除最赚的 1% / 5%
    trips_sorted = sorted(trips, key=lambda x: x[3], reverse=True)
    n = len(trips_sorted)
    conc = {"round_trips": n, "baseline": round(base.total_return, 6),
            "baseline_mdd": round(base.max_drawdown, 6),
            "benchmark": round(bench.total_return, 6)}
    total_pnl = sum(t[3] for t in trips_sorted)
    for label, frac in (("top1", 0.01), ("top5", 0.05), ("top10", 0.10)):
        k = max(1, int(round(n * frac)))
        top = trips_sorted[:k]
        blocked = frozenset(t[0] for t in top if t[0])
        cfg = PortfolioConfig(
            max_positions=CFG.max_positions,
            max_participation=CFG.max_participation,
            impact_coef=CFG.impact_coef,
            trail_pct=CFG.trail_pct,
            blocked_buy_uids=blocked,
        )
        pr = run_portfolio(results, cfg)
        conc[label] = {
            "k": k,
            "pnl_share": round(sum(t[3] for t in top) / total_pnl, 4) if total_pnl else None,
            "return": round(pr.total_return, 6),
            "mdd": round(pr.max_drawdown, 6),
            "calmar": round(pr.calmar, 3) if pr.calmar != float("inf") else None,
        }

    # 2a) 逐笔收益 bootstrap（复利）
    eq_by_date = dict(zip(base.dates, base.equity))
    rets = []
    for uid, entry_d, _exit_d, pnl in trips:
        eq = eq_by_date.get(entry_d)
        if eq and eq > 0:
            rets.append(pnl / eq)
    rnd = random.Random(42)
    sims = []
    for _ in range(TRADE_BOOT):
        sample = [rets[rnd.randrange(len(rets))] for _ in range(len(rets))] if rets else []
        acc = 1.0
        for r in sample:
            acc *= 1 + r
        sims.append(acc - 1)
    trade_boot = {
        "trades": len(rets),
        "mean_return": round(statistics.mean(sims), 6) if sims else None,
        "p05": round(pct(sims, 0.05), 6) if sims else None,
        "p25": round(pct(sims, 0.25), 6) if sims else None,
        "median": round(statistics.median(sims), 6) if sims else None,
        "p75": round(pct(sims, 0.75), 6) if sims else None,
        "p95": round(pct(sims, 0.95), 6) if sims else None,
        "p_beat_benchmark": round(sum(1 for x in sims if x > bench.total_return) / len(sims), 4)
        if sims else None,
    }

    # 2b) 股票池子抽样
    keys = list(results)
    rnd2 = random.Random(7)
    sub_rets, sub_excess = [], []
    for _ in range(SYMBOL_BOOT):
        pick = rnd2.sample(keys, min(SUBSET, len(keys)))
        sub = {k: results[k] for k in pick}
        pr = run_portfolio(sub, CFG)
        b = equal_weight_benchmark(sub)
        sub_rets.append(pr.total_return)
        sub_excess.append(pr.total_return - b.total_return)
    sym_boot = {
        "draws": SYMBOL_BOOT,
        "subset": min(SUBSET, len(keys)),
        "return_median": round(statistics.median(sub_rets), 6),
        "return_p05": round(pct(sub_rets, 0.05), 6),
        "return_p95": round(pct(sub_rets, 0.95), 6),
        "p_beat_benchmark": round(sum(1 for x in sub_excess if x > 0) / len(sub_excess), 4),
    }

    report = {
        "generated": date.today().isoformat(),
        "universe": {"symbols": len(results), "window": [OOS_START, END]},
        "benchmark_return": round(bench.total_return, 6),
        "concentration": conc,
        "trade_bootstrap": trade_boot,
        "symbol_bootstrap": sym_boot,
        "yearly": yearly(base),
        "baseline": {
            "return": round(base.total_return, 6),
            "mdd": round(base.max_drawdown, 6),
            "calmar": round(base.calmar, 3) if base.calmar != float("inf") else None,
        },
    }

    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"distribution_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"distribution_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    c = rep["concentration"]
    lines = [
        "# 组合收益分布与显著性检验",
        "",
        f"- 生成：{rep['generated']}",
        f"- 股票池：{rep['universe']['symbols']} 只，窗口 {rep['universe']['window'][0]} ~ "
        f"{rep['universe']['window'][1]}",
        f"- 基准（等权买入持有）：{rep['benchmark_return']:.2%}",
        f"- 基线：{rep['baseline']['return']:.2%}，回撤 {rep['baseline']['mdd']:.2%}，"
        f"Calmar {rep['baseline']['calmar']}",
        "",
        "## 交易集中度（剔除最赚交易后重跑）",
        "",
        "| 场景 | 剔除笔数 | 占净利润 | 收益 | 回撤 | Calmar |",
        "|---|---|---|---|---|---|",
        f"| 基线 | 0 | - | {c['baseline']:.2%} | {c['baseline_mdd']:.2%} | - |",
    ]
    for key, label in (("top1", "剔除前1%"), ("top5", "剔除前5%"), ("top10", "剔除前10%")):
        v = c.get(key)
        if v:
            lines.append(
                f"| {label} | {v['k']} | {v['pnl_share']:.1%} | {v['return']:.2%} | "
                f"{v['mdd']:.2%} | {v['calmar']} |"
            )
    tb = rep["trade_bootstrap"]
    sb = rep["symbol_bootstrap"]
    lines += [
        "",
        "## Bootstrap",
        "",
        "| 检验 | 样本 | 中位 | 5% 分位 | 95% 分位 | 跑赢基准概率 |",
        "|---|---|---|---|---|---|",
        f"| 逐笔收益重抽样 | {tb['trades']} 笔 | {tb['median']:.2%} | {tb['p05']:.2%} | "
        f"{tb['p95']:.2%} | {tb['p_beat_benchmark']:.1%} |",
        f"| 股票池子抽样 | {sb['draws']} 次 × {sb['subset']} 只 | {sb['return_median']:.2%} | "
        f"{sb['return_p05']:.2%} | {sb['return_p95']:.2%} | {sb['p_beat_benchmark']:.1%} |",
        "",
        "## 年度收益",
        "",
        "| 年份 | 收益 |",
        "|---|---|",
    ]
    for y, r in rep["yearly"].items():
        lines.append(f"| {y} | {r:.2%} |")
    lines += ["", "> 剔除交易为反事实检验（假定这些买入信号未触发），不是可执行策略。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
