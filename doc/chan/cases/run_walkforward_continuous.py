"""A3-lite：连续净值 walk-forward（不重置本金、不强制空仓）。

与 ``run_walkforward.py`` 的差别
--------------------------------
- 旧脚本按年切窗口、每年重置 100 万本金、按年边界强制空仓，再把 5 个独立年份连乘；
- 本脚本在**一整段日历**上跑一次组合，持仓与现金跨年连续，年度收益从同一条净值曲线切分。

这解决的是「能不能把 286% 当真实复利」的问题，不涉及参数再选（参数用 `tuned_portfolio()` 固定）。

只读：不写数据库，只落 ``doc/chan/cases/walkforward_continuous_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import pathlib
import statistics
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

from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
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

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2020-01-02"
MIN_BARS = 250


def yearly(dates, equity):
    """从一条连续净值曲线切年度收益。"""
    out = {}
    last_of_year = {}
    for d, v in zip(dates, equity):
        last_of_year[d.year] = (d, v)
    years = sorted(last_of_year)
    prev = equity[0]
    for year in years:
        _, value = last_of_year[year]
        out[str(year)] = {
            "end_date": last_of_year[year][0].isoformat(),
            "equity": round(value, 2),
            "return": round(value / prev - 1, 6) if prev > 0 else None,
        }
        prev = value
    return out


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    results, skipped = {}, {}
    for code in SYMBOLS:
        try:
            bars = loader.load(code, START, end)
        except DataUnavailable as exc:
            skipped[code] = str(exc)
            continue
        if len(bars) < MIN_BARS:
            skipped[code] = f"bars={len(bars)} < {MIN_BARS}"
            continue
        for i, b in enumerate(bars):
            b.idx = i
        results["%s%s" % ("SH" if code[0] in "56" else "SZ", code)] = analyze(
            bars, trading_params()
        )
    loader.close()

    cfg = tuned_portfolio()
    results, _superseded = maybe_stream_results(results, trading_params())
    pf = run_portfolio(results, cfg)
    bench = equal_weight_benchmark(results, cfg.initial_cash)
    metrics = pf.to_dict()

    exposures = [
        c / max(cfg.max_positions, 1) for c in pf.holdings_count
    ]
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": START,
            "end": end,
            "symbols": len(results),
            "skipped": skipped,
            "params": "trading_params() + tuned_portfolio()",
            "config": {
                "max_positions": cfg.max_positions,
                "trail_pct": cfg.trail_pct,
                "max_participation": cfg.max_participation,
                "impact_coef": cfg.impact_coef,
            },
            "note": "连续净值：持仓与现金跨年，不重置本金、不强制空仓",
        },
        "metrics": metrics,
        "yearly": yearly(pf.dates, pf.equity),
        "benchmark": {
            "metrics": bench.to_dict(),
            "yearly": yearly(bench.dates, bench.equity),
        },
        "exposure_median": round(statistics.median(exposures), 4) if exposures else None,
        "trades": len(pf.trades),
        "rejections": len(pf.rejections),
    }


def to_markdown(rep: dict) -> str:
    m, b = rep["metrics"], rep["benchmark"]["metrics"]
    lines = [
        "# 连续净值 walk-forward（A3-lite）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['start']} ~ {rep['scope']['end']}（{rep['scope']['symbols']} 只）",
        f"- 口径：{rep['scope']['params']}；10 仓、移动止损 {rep['scope']['config']['trail_pct']:.0%}、"
        f"参与率 {rep['scope']['config']['max_participation']:.0%}、冲击 {rep['scope']['config']['impact_coef']}",
        f"- {rep['scope']['note']}",
        "",
        "## 汇总（连续）",
        "",
        "| 指标 | 策略 | 等权基准 |",
        "| --- | ---: | ---: |",
        f"| 总收益 | {m['total_return']:+.2%} | {b['total_return']:+.2%} |",
        f"| 最大回撤 | {m['max_drawdown']:.2%} | {b['max_drawdown']:.2%} |",
        f"| Calmar | {m['calmar']} | {b['calmar']} |",
        f"| 回合 / 胜率 | {m['round_trips']} / {m['win_rate']:.2%} | — |",
        f"| 盈亏比 | {m['profit_factor']} | — |",
        f"| 持仓暴露（中位） | {rep['exposure_median']:.2%} | — |",
        "",
        "## 逐年（同一条净值曲线切分）",
        "",
        "| 年份 | 策略 | 基准 | 超额 | 期末权益 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for year, item in rep["yearly"].items():
        base = rep["benchmark"]["yearly"].get(year, {}).get("return")
        edge = (item["return"] - base) if (item["return"] is not None and base is not None) else None
        lines.append(
            f"| {year} | {_pct(item['return'])} | {_pct(base)} | {_pct(edge)} | {item['equity']:,.0f} |"
        )
    lines += [
        "",
        "## 退出原因分布（A2）",
        "",
        "| 原因 | 笔数 |",
        "| --- | ---: |",
    ]
    for reason, count in (m.get("exit_reason_counts") or {}).items():
        lines.append(f"| {reason} | {count} |")
    lines.append("")
    return "\n".join(lines)


def _pct(value) -> str:
    return "—" if value is None else f"{value:+.2%}"


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + output_suffix()
    (out / f"walkforward_continuous_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"walkforward_continuous_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
