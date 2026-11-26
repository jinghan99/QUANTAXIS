"""D1：10 日 dry-run 撮合对账（paper.simulate vs run_portfolio）。

口径
----
- 两个引擎都从**空账户 + 1,000,000 现金**起跑，窗口取最近 10 个交易日；
- 结构/信号来自同一份全历史分析（窗口只影响成交，不影响信号定义）；
- 对账字段：``(dt, symbol, side, shares, price, reason)``，差异必须为 0；
- 同时核对逐日净值（``equity``）。

只读：输出 ``doc/chan/cases/paper_dryrun_YYYYMMDD.{json,md}``。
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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.paper import simulate  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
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
START = "2020-01-02"
WINDOW_DAYS = 10


class Slice:
    """复用原始分析结果，只替换 bars_raw（信号/中枢保持不变）。"""

    def __init__(self, base, bars):
        self.symbol = base.symbol
        self.bars_raw = bars
        self.signals = base.signals
        self.zs_list = base.zs_list


def key(trade) -> tuple:
    return (
        trade.dt.isoformat(sep=" "),
        trade.symbol,
        trade.side,
        trade.shares,
        round(trade.price, 6),
        trade.reason,
    )


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    results = {}
    for code in SYMBOLS:
        market = "SH" if code[0] in "56" else "SZ"
        bars = loader.load(code, START, end)
        if len(bars) < 250:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[f"{market}{code}"] = analyze(bars, trading_params())
    loader.close()

    calendar = sorted({b.dt.date() for res in results.values() for b in res.bars_raw})
    window = calendar[-WINDOW_DAYS:]
    start_day = window[0]

    sliced = {}
    for symbol, res in results.items():
        bars = [b for b in res.bars_raw if b.dt.date() >= start_day]
        if bars:
            sliced[symbol] = Slice(res, bars)

    cfg = tuned_portfolio()
    reference = run_portfolio(sliced, cfg)
    dry = simulate(results, cfg, start=start_day)

    ref_keys = [key(t) for t in reference.trades]
    dry_keys = [key(t) for t in dry["trades"]]
    mismatches = [
        {"index": i, "reference": r, "dryrun": d}
        for i, (r, d) in enumerate(zip(ref_keys, dry_keys))
        if r != d
    ]
    length_diff = abs(len(ref_keys) - len(dry_keys))
    equity_diff = (
        round(abs(reference.equity[-1] - dry["equity"][-1]), 6)
        if reference.equity and dry["equity"]
        else None
    )
    passed = not mismatches and length_diff == 0 and (equity_diff in (0, 0.0, None))

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": start_day.isoformat(),
            "end": window[-1].isoformat(),
            "trading_days": len(window),
            "symbols": len(sliced),
            "config": {
                "max_positions": cfg.max_positions,
                "trail_pct": cfg.trail_pct,
                "max_participation": cfg.max_participation,
                "impact_coef": cfg.impact_coef,
            },
        },
        "status": "pass" if passed else "fail",
        "reference_trades": len(ref_keys),
        "dryrun_trades": len(dry_keys),
        "trades_mismatch": length_diff + len(mismatches),
        "mismatches": mismatches[:20],
        "equity_final_reference": reference.equity[-1] if reference.equity else None,
        "equity_final_dryrun": dry["equity"][-1] if dry["equity"] else None,
        "equity_diff": equity_diff,
        "rejections_reference": len(reference.rejections),
        "rejections_dryrun": len(dry["rejections"]),
    }


def to_markdown(rep: dict) -> str:
    scope = rep["scope"]
    lines = [
        "# D1：10 日 dry-run 撮合对账",
        "",
        f"- 生成：{rep['generated']}",
        f"- 窗口：{scope['start']} ~ {scope['end']}（{scope['trading_days']} 个交易日，{scope['symbols']} 只）",
        f"- 配置：{scope['config']}",
        f"- 结论：**{rep['status'].upper()}**",
        "",
        "| 项 | 参考（run_portfolio） | dry-run（paper.simulate） |",
        "| --- | ---: | ---: |",
        f"| 成交笔数 | {rep['reference_trades']} | {rep['dryrun_trades']} |",
        f"| 最终净值 | {rep['equity_final_reference']} | {rep['equity_final_dryrun']} |",
        f"| 拒单 | {rep['rejections_reference']} | {rep['rejections_dryrun']} |",
        "",
        f"- 逐笔差异：**{rep['trades_mismatch']}**；净值差异：**{rep['equity_diff']}**",
    ]
    if rep["mismatches"]:
        lines += ["", "## 差异明细", ""]
        for item in rep["mismatches"]:
            lines.append(f"- #{item['index']}: 参考 {item['reference']} ≠ dry-run {item['dryrun']}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"paper_dryrun_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"paper_dryrun_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
