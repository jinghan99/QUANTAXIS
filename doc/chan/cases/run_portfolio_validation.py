"""组合层容量/冲击/幸存者偏差压力测试。

场景
----
- ``no_capacity``：不限制成交规模（对照）
- ``capacity``：单笔不超过当日成交额的 5%，冲击成本 = 0.10 × 参与率

股票池
------
- 默认：`stock_list` 抽样 240（当前在市，存在幸存者偏差）
- ``SURVIVORSHIP=corrected``：追加 `stock_list_inactive_archive` 中有 2021+ 数据的退市股

用法::

    SURVIVORSHIP=corrected python doc/chan/cases/run_portfolio_validation.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from datetime import date

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_universe_validation import (  # noqa: E402
    END,
    IS_END,
    OOS_START,
    START,
    select_universe,
    window,
)
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

SCENARIOS = {
    "no_capacity": PortfolioConfig(max_positions=10),
    "capacity": PortfolioConfig(max_positions=10, max_participation=0.05, impact_coef=0.10),
}


def delisted_codes(limit: int = 80) -> list[str]:
    loader = DailyBarLoader()
    try:
        docs = list(
            loader.collection.database["stock_list_inactive_archive"].find(
                {}, {"_id": 0, "code": 1, "market": 1}
            )
        )
    finally:
        loader.close()
    out = [
        f"{d['market']}{d['code']}"
        for d in docs
        if d["code"][:2] in ("60", "00", "30", "68")
    ]
    return sorted(set(out))[:limit]


def load_bars(symbols: list[str], min_bars: int = 1200):
    loader = DailyBarLoader()
    raw, failed = {}, 0
    for sym in symbols:
        try:
            b = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            failed += 1
            continue
        if len(b) < min_bars:
            failed += 1
            continue
        raw[sym] = b
    loader.close()
    return raw, failed


def main() -> None:
    corrected = os.environ.get("SURVIVORSHIP") == "corrected"
    symbols = select_universe(240)
    raw, failed = load_bars(symbols)

    extra = {}
    if corrected:
        extra, extra_failed = load_bars(delisted_codes(), min_bars=120)
        failed += extra_failed
        raw.update(extra)

    eng = ChanEngine(ChanParams(zs_basis="bi"))
    windows = {"in_sample": (START, IS_END), "out_of_sample": (OOS_START, END)}
    prepared = {}
    for name, (s, e) in windows.items():
        prepared[name] = {}
        for sym, bars in raw.items():
            w = window(bars, s, e)
            if len(w) < 120:
                continue
            for i, b in enumerate(w):
                b.idx = i
            prepared[name][sym] = eng.analyze(w)

    report = {
        "generated": date.today().isoformat(),
        "survivorship_corrected": corrected,
        "universe": {
            "current": len(raw) - len(extra),
            "delisted": len(extra),
            "loaded": len(raw),
            "failed": failed,
        },
        "data": {
            "source": "quantaxis.stock_day",
            "adj": "raw",
            "zs_basis": "bi",
            "confirm": eng.params.confirm_mode,
        },
        "windows": {},
    }

    for name, results in prepared.items():
        bench = equal_weight_benchmark(results)
        block = {
            "symbols": len(results),
            "benchmark": {
                "total_return": round(bench.total_return, 6),
                "max_drawdown": round(bench.max_drawdown, 6),
                "calmar": round(bench.calmar, 3) if bench.calmar != float("inf") else None,
            },
            "scenarios": {},
        }
        for sname, cfg in SCENARIOS.items():
            pr = run_portfolio(results, cfg)
            block["scenarios"][sname] = pr.to_dict()
        report["windows"][name] = block

    stamp = date.today().strftime("%Y%m%d")
    suffix = "corrected" if corrected else "current"
    (HERE / f"portfolio_{stamp}_{suffix}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"portfolio_{stamp}_{suffix}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 组合层容量与幸存者偏差压力测试",
        "",
        f"- 生成：{rep['generated']}",
        f"- 股票池：当前在市 {rep['universe']['current']}，退市 {rep['universe']['delisted']}，"
        f"合计 {rep['universe']['loaded']}（失败 {rep['universe']['failed']}）",
        f"- 幸存者偏差修正：{'是' if rep['survivorship_corrected'] else '否'}",
        f"- 数据：`{rep['data']['source']}`（{rep['data']['adj']}），"
        f"确认口径 `{rep['data']['confirm']}`",
        "",
        "| 窗口 | 场景 | 总收益 | 最大回撤 | Calmar | 平均持仓 | 回合 | 胜率 | 拒绝委托 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, block in rep["windows"].items():
        b = block["benchmark"]
        lines.append(
            f"| {name} | 等权买入持有 | {b['total_return']} | {b['max_drawdown']} | "
            f"{b['calmar']} | - | - | - | - |"
        )
        for sname, s in block["scenarios"].items():
            lines.append(
                f"| {name} | {sname} | {s['total_return']} | {s['max_drawdown']} | "
                f"{s['calmar']} | {s['avg_positions']} | {s['round_trips']} | "
                f"{s['win_rate']} | {s['rejections']} |"
            )
    lines += [
        "",
        "> capacity 场景：单笔 ≤ 当日成交额 5%，冲击成本 = 0.10 × 参与率。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
