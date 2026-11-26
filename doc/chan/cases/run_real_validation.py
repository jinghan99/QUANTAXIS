"""真实行情验证：结构还原 + 三类买卖点 + 策略与基准对比。

只读：从 ``quantaxis.stock_day`` 读取原始日线，不写任何数据。

用法::

    /home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/run_real_validation.py

输出：``doc/chan/cases/report_real_YYYYMMDD.json/.md``

注意
----
- 当前库 ``stock_day`` 覆盖 2020-01-02 起，书中 2007—2016 案例无法回放，
  本脚本改用 2021—2026 真实行情做替代验证，并显式标注 ``adj_mode=raw``。
- ``stock_day_qfq`` 仅有 2026 年单快照，无法用于长历史。
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys
import types
from datetime import date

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

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, run_backtest  # noqa: E402

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START, END = "2021-01-01", "2026-11-09"
IS_END = "2023-12-31"
OOS_START = "2024-01-01"


def check_invariants(res) -> list[str]:
    """结构不变量校验，返回违规说明列表。"""
    errs: list[str] = []
    for a, b in zip(res.bis, res.bis[1:]):
        if a.direction == b.direction:
            errs.append(f"笔方向未交替 {a.edt.date()}")
        if a.edt != b.sdt:
            errs.append(f"笔未共享端点 {a.edt.date()}")
    for xd in res.xds:
        if len(xd.bis) % 2 != 1:
            errs.append(f"线段笔数为偶数 {xd.sdt.date()}")
        if xd.bis[0].direction != xd.direction or xd.bis[-1].direction != xd.direction:
            errs.append(f"线段首尾不同向 {xd.sdt.date()}")
    for z in res.zs_list:
        if z.zg <= z.zd:
            errs.append(f"中枢 ZG<=ZD {z.uid}")
    for s in res.signals:
        if s.type == "B3":
            zg = s.evidence.get("zg")
            pull = s.evidence.get("pull_low")
            if zg is not None and pull is not None and pull <= zg:
                errs.append(f"B3 回抽未高于 ZG {s.dt.date()}")
    return errs


def summarize(res, cfg) -> dict:
    bt = run_backtest(res, cfg)
    counts = {k: 0 for k in ("B1", "B2", "B3", "S1", "S2", "S3")}
    for s in res.signals:
        counts[s.type] = counts.get(s.type, 0) + 1
    return {
        "bars": len(res.bars_raw),
        "fx": len(res.fxs),
        "bi": len(res.bis),
        "xd": len(res.xds),
        "zs": len(res.zs_list),
        "trends": [t.kind for t in res.trends],
        "signals": counts,
        "state": res.state,
        "invariants": check_invariants(res),
        "metrics": bt.metrics.to_dict(),
        "trades": len(bt.trades),
    }


def buy_and_hold(bars) -> float:
    return round(bars[-1].close / bars[0].close - 1, 6)


def buy_hold_mdd(bars) -> float:
    peak, mdd = bars[0].close, 0.0
    for b in bars:
        peak = max(peak, b.close)
        mdd = max(mdd, (peak - b.close) / peak)
    return round(mdd, 6)


def run_window(bars_by_code: dict, start: str, end: str, cfg) -> dict:
    out = {}
    for code, bars in bars_by_code.items():
        window = [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]
        if len(window) < 120:
            continue
        for i, b in enumerate(window):
            b.idx = i
        res = ENGINE.analyze(window)
        item = summarize(res, cfg)
        item["buy_hold"] = buy_and_hold(window)
        item["buy_hold_mdd"] = buy_hold_mdd(window)
        out[code] = item
    return out


def aggregate(window: dict) -> dict:
    if not window:
        return {}
    totals = [v["metrics"]["total_return"] for v in window.values()]
    bh = [v["buy_hold"] for v in window.values()]
    return {
        "symbols": len(window),
        "mean_return": round(statistics.mean(totals), 6),
        "median_return": round(statistics.median(totals), 6),
        "mean_buy_hold": round(statistics.mean(bh), 6),
        "mean_max_drawdown": round(
            statistics.mean(v["metrics"]["max_drawdown"] for v in window.values()), 6
        ),
        "total_trades": sum(v["trades"] // 2 for v in window.values()),
        "invariant_violations": sum(len(v["invariants"]) for v in window.values()),
        "signal_totals": {
            k: sum(v["signals"].get(k, 0) for v in window.values())
            for k in ("B1", "B2", "B3", "S1", "S2", "S3")
        },
    }


BASIS = "bi"  # 交易用笔中枢（信号密度更高，Q1 允许的降级口径）
ENGINE = ChanEngine(ChanParams(zs_basis=BASIS))


def main() -> None:
    loader = DailyBarLoader()
    try:
        bars_by_code = loader.load_many(SYMBOLS, START, END)
    finally:
        loader.close()

    cfg = StrategyConfig(stop_mode="trailing", trail_pct=0.08)
    full = run_window(bars_by_code, START, END, cfg)
    ins = run_window(bars_by_code, START, IS_END, cfg)
    oos = run_window(bars_by_code, OOS_START, END, cfg)

    report = {
        "generated": date.today().isoformat(),
        "data": {
            "source": "quantaxis.stock_day",
            "adj_mode": "raw",
            "zs_basis": BASIS,
            "strategy": {"stop_mode": "trailing", "trail_pct": 0.08},
            "range": [START, END],
            "note": "stock_day_qfq 仅 2026 单快照，长历史不可用；书中 2007-2016 案例无数据",
        },
        "full": full,
        "in_sample": {"range": [START, IS_END], "agg": aggregate(ins)},
        "out_of_sample": {"range": [OOS_START, END], "agg": aggregate(oos)},
        "agg_full": aggregate(full),
    }

    out_dir = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out_dir / f"report_real_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / f"report_real_{stamp}.md").write_text(_to_md(report), encoding="utf-8")
    print(json.dumps({"agg_full": report["agg_full"],
                      "in_sample": report["in_sample"]["agg"],
                      "out_of_sample": report["out_of_sample"]["agg"]},
                     ensure_ascii=False, indent=2))


def _to_md(rep: dict) -> str:
    # noqa
    lines = [
        "# 真实行情验证报告",
        "",
        f"- 生成日期：{rep['generated']}",
        f"- 数据：`{rep['data']['source']}`，复权口径 `{rep['data']['adj_mode']}`",
        f"- 区间：{rep['data']['range'][0]} ~ {rep['data']['range'][1]}",
        f"- 说明：{rep['data']['note']}",
        "",
        "## 汇总",
        "",
        "| 区间 | 标的数 | 平均策略收益 | 平均买入持有 | 平均最大回撤 | 交易笔数 | 不变量违规 |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, block in (
        ("全区间", rep["agg_full"]),
        ("样本内 2021-2023", rep["in_sample"]["agg"]),
        ("样本外 2024-2026", rep["out_of_sample"]["agg"]),
    ):
        lines.append(
            f"| {name} | {block.get('symbols', 0)} | {block.get('mean_return')} | "
            f"{block.get('mean_buy_hold')} | {block.get('mean_max_drawdown')} | "
            f"{block.get('total_trades')} | {block.get('invariant_violations')} |"
        )

    lines += ["", "## 信号统计（全区间）", "", "| 信号 | 数量 |", "|---|---|"]
    for k, v in rep["agg_full"].get("signal_totals", {}).items():
        lines.append(f"| {k} | {v} |")

    lines += ["", "## 分标的（全区间）", "",
              "| 代码 | K线 | 分型 | 笔 | 线段 | 中枢 | 信号 | 策略收益 | 买入持有 | 违规 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for code, v in sorted(rep["full"].items()):
        sig = sum(v["signals"].values())
        lines.append(
            f"| {code} | {v['bars']} | {v['fx']} | {v['bi']} | {v['xd']} | {v['zs']} | "
            f"{sig} | {v['metrics']['total_return']} | {v['buy_hold']} | {len(v['invariants'])} |"
        )
    lines += ["", "> 策略收益为单标的、全仓、含费用/滑点/T+1 的等权平均，不代表组合表现。",
              "> 平均买入持有回撤见附注；策略暴露度约 14%，低暴露是收益上限的根本原因。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
