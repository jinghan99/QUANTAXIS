"""候选配置 candidate_profit75 的预登记验证（只读，一次性）。

预登记口径（在运行前固定，不允许事后调整）
------------------------------------------
- 训练/定参：2020-01-01 ~ 2023-12-31（本轮不重新搜索参数，直接验证已冻结的 15% / 0.75）；
- 样本外检验：2024-01-01 ~ 2026-11-13；
- 封存窗口：2025-11-14 起（**本次为正式闸门第一次查看**，之后不得再用于调参）。

三套检查
--------
1. C3：月份聚类 bootstrap（全样本 / 剔除最赚 1% / 5%），含去偏股票池（当前 + 归档）；
2. robustness：连续净值逐年收益与窗口内最大回撤；
3. 封存：只看一次，报告 CI 与 drop-5% CI。

只读：输出 ``doc/chan/cases/candidate_validation_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import math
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

from run_cluster_stats import round_trips, summarize  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    candidate_profit75,
    trading_params,
    tuned_portfolio,
)
from QUANTAXIS.QAStrategy.chan.stream import (  # noqa: E402
    maybe_stream_results,
    output_suffix,
)

LISTED = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2020-01-02"
IS_END = "2023-12-31"
OOS_START = "2024-01-01"
SEALED_START = "2025-11-14"


def drop_top(trips, pct):
    usable = [t for t in trips if t["return_pct"] is not None]
    if not usable:
        return []
    ordered = sorted(usable, key=lambda t: t["return_pct"], reverse=True)
    k = max(1, math.ceil(len(ordered) * pct))
    keep = {id(t) for t in ordered[k:]}
    return [t for t in trips if id(t) in keep]


def window_stats(pf, start, end):
    idx = [i for i, d in enumerate(pf.dates) if start <= d.isoformat() <= end]
    if not idx:
        return {"status": "insufficient_samples"}
    equity = [pf.equity[i] for i in idx]
    total = equity[-1] / equity[0] - 1
    peak, mdd = equity[0], 0.0
    for value in equity:
        peak = max(peak, value)
        mdd = max(mdd, (peak - value) / peak if peak > 0 else 0.0)
    return {"start": idx[0], "end": idx[-1], "return": round(total, 6),
            "max_drawdown": round(mdd, 6)}


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = [(market_of(c), c) for c in LISTED]
    seen = set(pairs)
    for row in loader.collection.database["stock_list_inactive_archive"].find(
        {}, {"_id": 0, "market": 1, "code": 1}
    ):
        pair = (str(row["market"]), str(row["code"]))
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    results = {}
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < 250:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[symbol] = analyze(bars, trading_params())

    report = {"generated": datetime.now().isoformat(timespec="seconds"),
              "scope": {"start": START, "end": end, "symbols": len(results),
                        "is_end": IS_END, "oos_start": OOS_START,
                        "sealed_start": SEALED_START,
                        "preregistered": True},
              "configs": {}}

    results, superseded = maybe_stream_results(results, trading_params())
    for name, cfg in (("baseline", tuned_portfolio()), ("candidate_profit75", candidate_profit75())):
        pf = run_portfolio(results, cfg)
        trips = round_trips(pf.trades)
        windows = {
            "full": [t for t in trips if True],
            "is": [t for t in trips if t["date"].isoformat() <= IS_END],
            "oos": [t for t in trips if t["date"].isoformat() >= OOS_START],
            "sealed": [t for t in trips if t["date"].isoformat() >= SEALED_START],
        }
        entry = {"metrics": {k: pf.to_dict()[k] for k in
                             ("total_return", "max_drawdown", "calmar", "round_trips",
                              "win_rate", "profit_factor")},
                 "windows": {}}
        for label, subset in windows.items():
            entry["windows"][label] = {
                "full": summarize(subset),
                "drop_top5": summarize(drop_top(subset, 0.05)),
            }
        entry["robustness"] = {
            "is": window_stats(pf, START, IS_END),
            "oos": window_stats(pf, OOS_START, end),
            "sealed": window_stats(pf, SEALED_START, end),
        }
        report["configs"][name] = entry

    verdict = {}
    for name, entry in report["configs"].items():
        for label in ("full", "is", "oos", "sealed"):
            cell = entry["windows"][label]["drop_top5"]
            ci = cell.get("mean_ci") or [None, None]
            verdict[f"{name}:{label}"] = bool(ci[0] is not None and ci[0] > 0)
    report["verdict_drop5_ci_above_zero"] = verdict
    return report


def to_markdown(rep: dict) -> str:
    s = rep["scope"]
    lines = [
        "# 候选配置预登记验证（candidate_profit75）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 股票池：{s['symbols']} 只（当前 + 归档，去偏），{s['start']} ~ {s['end']}",
        f"- 预登记：训练 ≤ {s['is_end']}；样本外 ≥ {s['oos_start']}；封存 ≥ {s['sealed_start']}",
        "",
    ]
    for name, entry in rep["configs"].items():
        m = entry["metrics"]
        lines += [
            f"## {name}",
            "",
            f"组合：收益 {m['total_return']:+.2%} / 回撤 {m['max_drawdown']:.2%} / "
            f"Calmar {m['calmar']} / 回合 {m['round_trips']} / 胜率 {m['win_rate']:.2%}",
            "",
            "| 窗口 | 回合 | 均值 | 全样本 CI | 剔除 5% CI | 下界>0 |",
            "| --- | ---: | ---: | --- | --- | --- |",
        ]
        for label in ("full", "is", "oos", "sealed"):
            cell = entry["windows"][label]["full"]
            d5 = entry["windows"][label]["drop_top5"]
            if cell.get("status") != "available":
                lines.append(f"| {label} | 0 | — | — | — | — |")
                continue
            ci = cell["mean_ci"]
            ci5 = d5.get("mean_ci") or [None, None]
            ok = "✅" if (ci5[0] is not None and ci5[0] > 0) else "❌"
            lines.append(
                f"| {label} | {cell['trades']} | {cell['mean_return']:+.2%} | "
                f"[{ci[0]:+.2%}, {ci[1]:+.2%}] | "
                f"[{_pct(ci5[0])}, {_pct(ci5[1])}] | {ok} |"
            )
        rob = entry["robustness"]
        lines += ["", "| 区间 | 收益 | 最大回撤 |", "| --- | ---: | ---: |"]
        for label in ("is", "oos", "sealed"):
            item = rob[label]
            if item.get("status") == "insufficient_samples":
                lines.append(f"| {label} | — | — |")
                continue
            lines.append(f"| {label} | {item['return']:+.2%} | {item['max_drawdown']:.2%} |")
        lines.append("")
    return "\n".join(lines)


def _pct(value) -> str:
    return "—" if value is None else f"{value:+.2%}"


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + output_suffix()
    (out / f"candidate_validation_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"candidate_validation_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
