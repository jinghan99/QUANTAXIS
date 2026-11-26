"""A4：组合净值对账（盯市 + 成交价差 − 费用 + 残差）。

验收口径：全区间残差占比 <0.1%；最大回撤窗口残差占比 <0.1%。
只读：不写数据库，只落 ``doc/chan/cases/reconciliation_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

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

from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable  # noqa: E402
from QUANTAXIS.QAStrategy.chan.metrics import reconcile_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2021-01-01"
MIN_BARS = 250


def max_drawdown_window(dates, equity):
    peak, peak_i, best = equity[0], 0, (0.0, 0, 0)
    for i, value in enumerate(equity):
        if value > peak:
            peak, peak_i = value, i
        depth = (peak - value) / peak if peak > 0 else 0.0
        if depth > best[0]:
            best = (depth, peak_i, i)
    return best[1], best[2]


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
        for i, bar in enumerate(bars):
            bar.idx = i
        results["%s%s" % ("SH" if code[0] in "56" else "SZ", code)] = analyze(
            bars, trading_params()
        )
    loader.close()

    bars_by_symbol = {sym: res.bars_raw for sym, res in results.items()}
    reports = {}
    for name, cfg in (
        ("tuned_portfolio", tuned_portfolio()),
        ("default", PortfolioConfig()),
    ):
        pf = run_portfolio(results, cfg)
        recon = reconcile_portfolio(pf.dates, pf.equity, pf.trades, bars_by_symbol)
        i0, i1 = max_drawdown_window(pf.dates, pf.equity)
        # 窗口残差必须取自同一次全区间对账的逐日序列：
        # 单独切一段日期会丢失“期初已持仓/已持仓成本”，产生伪残差。
        window_start = pf.dates[i0]
        window_end = pf.dates[i1]
        rows = [
            row for row in recon["daily"]
            if window_start < _as_date(row["date"]) <= window_end
        ]
        window = {
            "total_equity_change": round(sum(r["equity_change"] for r in rows), 6),
            "mark_to_market": round(sum(r["mark_to_market"] for r in rows), 6),
            "trade_gap": round(sum(r["trade_gap"] for r in rows), 6),
            "fees": round(sum(r["fees"] for r in rows), 6),
            "residual": round(sum(r["residual"] for r in rows), 6),
        }
        window["residual_ratio"] = (
            round(abs(window["residual"]) / abs(window["total_equity_change"]), 8)
            if window["total_equity_change"] else None
        )
        window["peak_date"] = window_start.isoformat()
        window["trough_date"] = window_end.isoformat()
        reports[name] = {
            "metrics": pf.to_dict(),
            "full": {k: recon[k] for k in (
                "total_equity_change", "mark_to_market", "trade_gap",
                "fees", "residual", "residual_ratio", "max_abs_daily_residual",
            )},
            "drawdown_window": {
                **{k: window[k] for k in (
                    "total_equity_change", "mark_to_market", "trade_gap",
                    "fees", "residual", "residual_ratio",
                    "peak_date", "trough_date",
                )},
            },
        }
    bench = equal_weight_benchmark(results, tuned_portfolio().initial_cash)
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": START,
            "end": end,
            "symbols": len(results),
            "skipped": skipped,
            "note": "对账口径：期初持仓按上一已知收盘估值；停牌日沿用最后收盘",
        },
        "reports": reports,
        "benchmark_total_return": bench.to_dict()["total_return"],
    }


def to_markdown(rep: dict) -> str:
    lines = [
        "# 组合净值对账（A4）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['start']} ~ {rep['scope']['end']}（{rep['scope']['symbols']} 只）",
        f"- {rep['scope']['note']}",
        "",
    ]
    for name, item in rep["reports"].items():
        full, win = item["full"], item["drawdown_window"]
        lines += [
            f"## {name}",
            "",
            "| 项 | 全区间 | 最大回撤窗口 |",
            "| --- | ---: | ---: |",
            f"| 净值变动 | {full['total_equity_change']:,.2f} | {win['total_equity_change']:,.2f} |",
            f"| 盯市 | {full['mark_to_market']:,.2f} | {win['mark_to_market']:,.2f} |",
            f"| 成交价差 | {full['trade_gap']:,.2f} | {win['trade_gap']:,.2f} |",
            f"| 费用 | {full['fees']:,.2f} | {win['fees']:,.2f} |",
            f"| **残差** | **{full['residual']:,.6f}** | **{win['residual']:,.6f}** |",
            f"| 残差占比 | {_pct(full['residual_ratio'])} | {_pct(win['residual_ratio'])} |",
            "",
        ]
        lines.append(
            f"- 最大回撤窗口：{win['peak_date']} → {win['trough_date']}；"
            f"全日最大绝对残差 {full['max_abs_daily_residual']:,.6f}"
        )
        lines.append("")
    return "\n".join(lines)


def _pct(value) -> str:
    return "—" if value is None else f"{value:.6%}"


def _as_date(text: str):
    return date.fromisoformat(text)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"reconciliation_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"reconciliation_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
