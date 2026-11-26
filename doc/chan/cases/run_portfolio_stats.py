"""Wave 4：组合层日超额 + 月份块 bootstrap + 多重比较校正（只读）。

与旧口径的差别
--------------
旧报告主指标是「回合均值收益」（iid 假设、忽略同期相关与仓位空闲）；
本脚本改为**组合层**：

1. 组合日收益 = ``PortfolioResult.equity`` 的逐日收益；
2. 基准 = 同一股票池的**等权买入持有**日收益（只在该日有完整「前收/收盘」的标的才计入）；
3. 日超额 = 组合日收益 − 基准日收益；
4. 区间用**月份块 bootstrap**（同月相关，比 iid 保守）；
5. 多个假设（配置 × 口径）用 **Holm-Bonferroni** 校正。

用法
----
``QA_PERSISTENCE=incremental python doc/chan/cases/run_portfolio_stats.py --limit 30``
``QA_PERSISTENCE=incremental python doc/chan/cases/run_portfolio_stats.py --limit 0``  # 全池

只读：结果写入 ``doc/chan/cases/portfolio_stats_YYYYMMDD[_incremental][_d30].{json,md}``。
"""
from __future__ import annotations

import argparse
import json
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

from run_c3_debias import LISTED_SAMPLE, MIN_BARS, START, archived_symbols  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.metrics import (  # noqa: E402
    bootstrap_max_drawdown,
    bootstrap_sharpe,
    daily_returns,
    geometric_annualized,
    holm_bonferroni,
    information_ratio,
    monthly_block_bootstrap,
)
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

SEED = 20261115


def _round(value):
    return None if value is None else round(value, 6)


def equal_weight_benchmark(pf_dates, closes_by_symbol) -> list[float]:
    """同池等权买入持有的日收益序列（与 ``pf_dates[1:]`` 对齐）。"""
    out = []
    prev = {}
    for day in pf_dates:
        today = {
            symbol: mapping[day]
            for symbol, mapping in closes_by_symbol.items()
            if day in mapping
        }
        if prev:
            rets = [
                today[s] / prev[s] - 1
                for s in today
                if s in prev and prev[s] > 0
            ]
            out.append(sum(rets) / len(rets) if rets else 0.0)
        else:
            out.append(0.0)
        prev = today
    return out[1:]


def build_universe(loader, limit: int) -> list[tuple[str, str]]:
    pairs = [(market_of(c), c) for c in LISTED_SAMPLE]
    if limit <= 0 or limit > len(pairs):
        seen = set(pairs)
        for pair in archived_symbols(loader):
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)
    return pairs[:limit] if limit > 0 else pairs


def main(limit: int) -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = build_universe(loader, limit)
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

    results, superseded = maybe_stream_results(results, trading_params())

    # 基准固定用「当前样本 30 只」的等权买入持有：
    # 归档代码多为退市股，纳入基准会得到 -27%/年 的退化基准（见报告 notes）。
    listed = {f"{market_of(c)}{c}" for c in LISTED_SAMPLE}
    benchmark_symbols = sorted(s for s in results if s in listed)
    closes_by_symbol = {
        symbol: {bar.dt.date(): bar.close for bar in results[symbol].bars_raw}
        for symbol in benchmark_symbols
    }

    base = tuned_portfolio()

    def variant(**kwargs) -> PortfolioConfig:
        return PortfolioConfig(**{**base.__dict__, **kwargs})

    configs = {
        "no_capacity": PortfolioConfig(max_positions=10, trail_pct=0.08),
        "capacity_5pct": base,
        "reduce_50": variant(reduce_on_zs_retrace=True, reduce_fraction=0.5),
        "rank_weighted": variant(rank_weighting=True),
    }

    reports = {}
    for name, cfg in configs.items():
        pf = run_portfolio(results, cfg)
        port = daily_returns(pf.equity)
        dates = pf.dates[1:]
        bench = equal_weight_benchmark(pf.dates, closes_by_symbol)
        n = min(len(port), len(bench), len(dates))
        port, bench, dates = port[-n:], bench[-n:], dates[-n:]
        excess = [p - b for p, b in zip(port, bench)]
        reports[name] = {
            "metrics": {
                key: pf.to_dict()[key]
                for key in ("total_return", "max_drawdown", "calmar",
                            "round_trips", "win_rate", "profit_factor")
            },
            "trading_days": n,
            "portfolio_cagr": _round(geometric_annualized(port)),
            "benchmark_cagr": _round(geometric_annualized(bench)),
            "portfolio_annualized_arithmetic": round(sum(port) / n * 252, 6) if n else None,
            "benchmark_annualized_arithmetic": round(sum(bench) / n * 252, 6) if n else None,
            "excess": information_ratio(excess),
            "excess_bootstrap": monthly_block_bootstrap(dates, excess, seed=SEED),
            "sharpe_bootstrap": bootstrap_sharpe(dates, port, seed=SEED),
            "drawdown_bootstrap": bootstrap_max_drawdown(dates, port, seed=SEED),
        }

    # 多重比较：每个配置的「超额均值 > 0」+「回合均值 > 0」一起校正
    labels, pvalues = [], []
    for name, item in reports.items():
        boot = item["excess_bootstrap"]
        if boot.get("status") == "available":
            labels.append(f"{name}:excess")
            pvalues.append(boot["p_one_sided"])
        info = item["excess"]
        if info.get("status") == "available":
            # 正态近似（大样本）→ 转成单侧 p
            from math import erf, sqrt

            t = info["t_stat"]
            p = 0.5 * (1 - erf(t / sqrt(2)))
            labels.append(f"{name}:t_test")
            pvalues.append(p)
    adjusted = holm_bonferroni(pvalues) if pvalues else []
    multiple = [
        {"hypothesis": label, "p_raw": round(p, 6), "p_holm": round(adj, 6),
         "significant_5pct": adj < 0.05}
        for label, p, adj in zip(labels, pvalues, adjusted)
    ]

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": START,
            "end": end,
            "limit": limit,
            "symbols_requested": len(pairs),
            "symbols_analyzed": len(results),
            "skipped": len(skipped),
            "skipped_sample": skipped[:20],
            "benchmark": "当前样本 30 只等权买入持有（每日重算，仅计有前收的标的）",
            "benchmark_symbols": len(benchmark_symbols),
        },
        "persistence": {
            "mode": "incremental" if superseded is not None else "final",
            "superseded_signals": sum(superseded.values()) if superseded else 0,
        },
        "reports": reports,
        "multiple_comparison": multiple,
        "notes": [
            "基准为当前样本 30 只等权买入持有，非沪深300；换基准需单独报告",
            "不把归档退市股纳入基准：实测该「全池」等权基准年化 -26.6%，属退化基准",
            "CAGR 为几何年化；「年化超额(算术)」= 日均超额 × 252，二者口径不同，不可混读",
            "组合日收益来自 PortfolioResult.equity，含现金空闲拖累",
            "月份块 bootstrap 以自然月为块，2,000 次重抽样，seed=%d" % SEED,
            "Holm-Bonferroni 覆盖本报告全部假设，不跨报告合并",
        ],
    }


def _pct(v) -> str:
    return "—" if v is None else f"{v:+.2%}"


def to_markdown(rep: dict) -> str:
    scope = rep["scope"]
    lines = [
        "# Wave 4 · 组合层日超额 + 月份块 bootstrap + Holm 校正",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{scope['start']} ~ {scope['end']}；股票池请求 {scope['symbols_requested']} 只，"
        f"可用 {scope['symbols_analyzed']} 只（跳过 {scope['skipped']}）",
        f"- 口径：{rep['persistence']['mode']}（改写信号 {rep['persistence']['superseded_signals']} 个）",
        f"- 基准：{scope['benchmark']}",
        "",
        "| 配置 | 总收益 | CAGR | 基准 CAGR | 年化超额(算术) | 跟踪误差 | 信息比率 | 超额 95% CI（年化算术） | p(单侧) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    for name, item in rep["reports"].items():
        m, info, boot = item["metrics"], item["excess"], item["excess_bootstrap"]
        ci = boot.get("annualized_ci") or [None, None]
        lines.append(
            f"| {name} | {m['total_return']:+.2%} | {_pct(item['portfolio_cagr'])} | "
            f"{_pct(item['benchmark_cagr'])} | {_pct(info.get('annualized_excess'))} | "
            f"{info.get('annualized_vol', 0):.2%} | {info.get('information_ratio', '—')} | "
            f"[{_pct(ci[0])}, {_pct(ci[1])}] | {boot.get('p_one_sided', '—')} |"
        )
    lines += ["", "## Sharpe 区间与回撤分布（月份块 bootstrap）", "",
              "| 配置 | 夏普 | 夏普 95% CI | 观测回撤 | 回撤 p50 | 回撤 p95 | 最差 |",
              "| --- | ---: | --- | ---: | ---: | ---: | ---: |"]
    for name, item in rep["reports"].items():
        sh = item.get("sharpe_bootstrap") or {}
        dd = item.get("drawdown_bootstrap") or {}
        ci = (f"[{sh.get('ci_low')}, {sh.get('ci_high')}]"
              if sh.get("status") == "available" else "—")
        if dd.get("status") == "available":
            lines.append(
                f"| {name} | {sh.get('sharpe', '—')} | {ci} | {dd['observed']:.2%} | "
                f"{dd['p50']:.2%} | {dd['p95']:.2%} | {dd['worst']:.2%} |"
            )
        else:
            lines.append(f"| {name} | {sh.get('sharpe', '—')} | {ci} | — | — | — | — |")
    lines += [
        "",
        "## 多重比较（Holm-Bonferroni）",
        "",
        "| 假设 | p（原始） | p（Holm） | 5% 显著 |",
        "| --- | ---: | ---: | :---: |",
    ]
    for row in rep["multiple_comparison"]:
        lines.append(
            f"| {row['hypothesis']} | {row['p_raw']:.4f} | {row['p_holm']:.4f} | "
            f"{'✅' if row['significant_5pct'] else '❌'} |"
        )
    lines += ["", "口径限制："] + [f"- {n}" for n in rep["notes"]] + [""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=30,
                        help="0 或负数表示全池；否则只取前 N 只当前样本")
    args = parser.parse_args()
    rep = main(args.limit)
    tag = output_suffix() + ("" if args.limit <= 0 else f"_d{args.limit}")
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + tag
    (out / f"portfolio_stats_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"portfolio_stats_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
