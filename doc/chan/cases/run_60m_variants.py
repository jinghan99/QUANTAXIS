"""60min 变体对比：验证 DIAGNOSIS-60M 的 H1 / H2 / H3。

变体：
- base：B1/B2/B3 + 收盘止损 + 不限每日开仓
- H1：仅 B2/B3 入场
- H2：每日新开仓 ≤ 2
- H3：止损按 bar 最低价触发
- H1+H2+H3：组合

只读数据库；输出 ``variants60_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)
from QUANTAXIS.QAStrategy.chan.profiles import trading_params  # noqa: E402

START, END = "2026-09-01", "2026-11-10"

VARIANTS = {
    "base": PortfolioConfig(),
    "H1_B2B3": PortfolioConfig(buy_types=("B2", "B3")),
    "H2_daily2": PortfolioConfig(max_daily_entries=2),
    "H3_stop_low": PortfolioConfig(stop_on_low=True),
    "H1H2H3": PortfolioConfig(
        buy_types=("B2", "B3"), max_daily_entries=2, stop_on_low=True
    ),
}


def open_positions(pr) -> int:
    held = {}
    for t in pr.trades:
        held[t.symbol] = held.get(t.symbol, 0) + (t.shares if t.side == "buy" else -t.shares)
    return sum(1 for v in held.values() if v > 0)


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    eng = ChanEngine(trading_params())
    results = {}
    failed = 0
    for sym in symbols:
        try:
            bars = loader.load_min(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            failed += 1
            continue
        if len(bars) < 100:
            failed += 1
            continue
        for i, b in enumerate(bars):
            b.idx = i
        res = eng.analyze(bars)
        res.symbol = sym
        results[sym] = res
    loader.close()

    bench = equal_weight_benchmark(results)
    rows = {}
    for name, cfg in VARIANTS.items():
        pr = run_portfolio(results, cfg)
        d = pr.to_dict()
        d["open_positions"] = open_positions(pr)
        d["excess"] = round(pr.total_return - bench.total_return, 6)
        rows[name] = d
        print(f"{name}: ret={pr.total_return:.2%} mdd={pr.max_drawdown:.2%} "
              f"rt={len(pr.realized_pnls)} win={d['win_rate']:.1%}", flush=True)

    report = {
        "generated": date.today().isoformat(),
        "data": {"range": [START, END], "symbols": len(results), "failed": failed},
        "benchmark": {
            "total_return": round(bench.total_return, 6),
            "max_drawdown": round(bench.max_drawdown, 6),
        },
        "variants": rows,
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"variants60_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"variants60_{stamp}.md").write_text(_md(report), encoding="utf-8")


def _md(rep: dict) -> str:
    lines = [
        "# 60min 变体对比（H1/H2/H3）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 数据：{rep['data']['range'][0]} ~ {rep['data']['range'][1]}，"
        f"标的 {rep['data']['symbols']}（失败 {rep['data']['failed']}）",
        f"- 基准：{rep['benchmark']['total_return']:.2%}",
        "",
        "| 变体 | 总收益 | 回撤 | Calmar | 回合 | 胜率 | 暴露 | 未平仓 | 超额 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, d in rep["variants"].items():
        lines.append(
            f"| {name} | {d['total_return']:.2%} | {d['max_drawdown']:.2%} | {d['calmar']} | "
            f"{d['round_trips']} | {d['win_rate']:.1%} | {d['exposure_ratio']:.1%} | "
            f"{d['open_positions']} | {d['excess']:+.2%} |"
        )
    lines += ["", "> 60min 数据仅约 2 个月，样本极小；结论用于筛选假设，不作有效性定论。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
