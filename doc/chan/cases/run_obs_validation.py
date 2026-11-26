"""0 轴观测字段的分组胜率验证（只读，B1 标定用）。

用途
----
验证 ``evidence["obs"]`` 里的 0 轴观测是否对买点结果有区分力：

- ``pullback_zero.touched``：中枢是否把黄白线回拉到 0 轴附近；
- ``zero_axis.below_zero``：信号段末 DIF 是否在 0 轴下方；
- ``trend_stage.stage``：启动 / 主升 / 回抽 / 背驰段。

两类统计分开、不得互相替代
--------------------------
1. **信号级**：确认日收盘 → +20 bar 收盘的收益方向，按观测字段分组。
   这是 in-sample 描述性频率，不是样本外概率，也不是收益承诺。
2. **组合级**：``run_portfolio`` 实际成交的回合胜率 / 盈亏比。

样本口径
--------
- 数据：``quantaxis.stock_day`` 原始日线（``adj_mode=raw``），2021-01-01 ~ 2026-11-09；
- 只读：不写数据库，只落 ``doc/chan/cases/`` 的报告文件；
- 未做幸存者偏差修正、未加回退市代码，结论仅限本样本。

用法::

    /home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/run_obs_validation.py
"""
from __future__ import annotations

import json
import math
import pathlib
import random
import statistics
import sys
import types
from collections import defaultdict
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
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START, END = "2021-01-01", "2026-11-09"
HORIZON = 20
MIN_BARS = 250

BUY_TYPES = ("B1", "B2", "B3")


def wilson(successes: int, total: int, z: float = 1.96) -> list[float]:
    if total <= 0:
        return [0.0, 1.0]
    ratio = successes / total
    denom = 1 + z * z / total
    centre = (ratio + z * z / (2 * total)) / denom
    margin = z * math.sqrt(ratio * (1 - ratio) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def _auc(records: list[dict], flag) -> dict:
    """AUC：观测取值 → 是否盈利（Mann-Whitney，含 2000 次 bootstrap 区间）。"""
    true_pos = [r["return"] for r in records if flag(r)]
    false_pos = [r["return"] for r in records if not flag(r)]
    pos = [v for v in true_pos if v is not None]
    neg = [v for v in false_pos if v is not None]
    if len(pos) < 5 or len(neg) < 5:
        return {"status": "insufficient_samples", "n_pos": len(pos), "n_neg": len(neg)}

    def _auc_of(a: list[float], b: list[float]) -> float:
        wins = 0.0
        for x in a:
            for y in b:
                wins += 1.0 if x > y else 0.5 if x == y else 0.0
        return wins / (len(a) * len(b))

    point = _auc_of(pos, neg)
    rng = random.Random(20261113)
    samples = []
    for _ in range(2000):
        a = [pos[rng.randrange(len(pos))] for _ in pos]
        b = [neg[rng.randrange(len(neg))] for _ in neg]
        samples.append(_auc_of(a, b))
    samples.sort()
    return {
        "status": "available",
        "n_pos": len(pos),
        "n_neg": len(neg),
        "auc": round(point, 4),
        "auc_ci95": [round(samples[int(0.025 * len(samples))], 4),
                     round(samples[int(0.975 * len(samples))], 4)],
    }


def _edge(records: list[dict], flag) -> dict:
    """组均值 − 全样本均值的差，附 2000 次 bootstrap 区间。"""
    all_rets = [r["return"] for r in records if r["return"] is not None]
    group = [r["return"] for r in records if flag(r) and r["return"] is not None]
    if len(group) < 5 or len(all_rets) < 20:
        return {"status": "insufficient_samples", "samples": len(group),
                "edge": None, "edge_ci95": None}
    point = statistics.mean(group) - statistics.mean(all_rets)
    rng = random.Random(20261113)
    samples = []
    for _ in range(2000):
        g = [group[rng.randrange(len(group))] for _ in group]
        a = [all_rets[rng.randrange(len(all_rets))] for _ in all_rets]
        samples.append(statistics.mean(g) - statistics.mean(a))
    samples.sort()
    return {
        "status": "available",
        "samples": len(group),
        "edge": round(point, 6),
        "edge_ci95": [round(samples[int(0.025 * len(samples))], 6),
                      round(samples[int(0.975 * len(samples))], 6)],
    }


def _verdict(records: list[dict], flag, name: str) -> dict:
    """B1 预登记闸门（评审 #1 的 6 条），任一不满足即不得进入 B2。

    声明：bootstrap 为 iid 重抽样，未按标的/月份聚类，区间偏窄；
    因此「通过」只作下限参考，「不通过」结论更强。
    """
    usable = [r for r in records if r["return"] is not None]
    group = [r for r in usable if flag(r)]
    if not group:
        return {"name": name, "verdict": "insufficient_samples", "checks": {}}

    months = sorted({r["dt"][:7] for r in group})
    early = [r["return"] for r in group if r["dt"] <= "2023-12-31"]
    late = [r["return"] for r in group if r["dt"] >= "2024-01-01"]
    edge = _edge(records, flag)
    auc = _auc(records, flag)

    def win_rate(rets):
        return (sum(1 for v in rets if v > 0) / len(rets)) if rets else None

    tail = sorted((r["return"] for r in group), reverse=True)
    k5 = max(1, int(len(tail) * 0.05))
    tail_removed = tail[k5:]
    total_profit = sum(r["return"] for r in usable)
    group_profit = sum(tail)

    early_wr, late_wr = win_rate(early), win_rate(late)
    checks = {
        "n_signals>=250": len(group) >= 250,
        "n_months>=24": len(months) >= 24,
        "edge_ci_lower>0": bool(edge.get("edge_ci95") and edge["edge_ci95"][0] > 0),
        "auc>=0.60_and_ci_lower>0.50": bool(
            auc.get("auc") is not None
            and auc["auc"] >= 0.60
            and auc["auc_ci95"][0] > 0.50
        ),
        "oos_sign_consistent": bool(
            early_wr is not None and late_wr is not None
            and (early_wr - 0.5) * (late_wr - 0.5) > 0
        ),
        "tail5_removed_win>=50%": bool(tail_removed and win_rate(tail_removed) > 0.5),
        "drop_share>=20%_and_keep_profit>=60%": bool(
            total_profit > 0
            and (len(usable) - len(group)) / len(usable) >= 0.20
            and group_profit / total_profit >= 0.60
        ),
    }
    return {
        "name": name,
        "samples": len(group),
        "months": len(months),
        "win_rate_early": early_wr,
        "win_rate_late": late_wr,
        "edge": edge,
        "auc": auc,
        "tail5_win_rate": win_rate(tail_removed) if tail_removed else None,
        "checks": checks,
        "verdict": "pass" if all(checks.values()) else "blocked_by_pre_registered_gates",
    }


def _bucket(records: list[dict]) -> dict:
    usable = [r for r in records if r["return"] is not None]
    if not usable:
        return {"samples": 0, "status": "insufficient_samples"}
    wins = sum(1 for r in usable if r["return"] > 0)
    rets = [r["return"] for r in usable]
    return {
        "samples": len(usable),
        "status": "available",
        "win_rate": round(wins / len(usable), 4),
        "win_rate_ci95": wilson(wins, len(usable)),
        "mean_return": round(statistics.mean(rets), 6),
        "median_return": round(statistics.median(rets), 6),
        "avg_mae": round(statistics.mean(r["mae"] for r in usable if r["mae"] is not None), 6)
        if any(r["mae"] is not None for r in usable) else None,
    }


def signal_records(res) -> list[dict]:
    bars = res.bars_raw
    index = {b.dt: i for i, b in enumerate(bars)}
    out: list[dict] = []
    for sig in res.signals:
        if sig.type not in BUY_TYPES or sig.dt_confirm is None:
            continue
        i = index.get(sig.dt_confirm)
        if i is None or i + HORIZON >= len(bars):
            continue
        start = bars[i].close
        if start <= 0:
            continue
        window = bars[i : i + HORIZON + 1]
        lowest = min(b.close for b in window)
        obs = (sig.evidence.get("obs") or {})
        pull = obs.get("pullback_zero") or {}
        zero = obs.get("zero_axis") or {}
        stage = obs.get("trend_stage") or {}
        out.append(
            {
                "symbol": res.symbol,
                "type": sig.type,
                "dt": sig.dt_confirm.date().isoformat(),
                "return": round(bars[i + HORIZON].close / start - 1, 6),
                "mae": round(lowest / start - 1, 6),
                "touched": pull.get("touched"),
                "pullback_status": pull.get("status"),
                "below_zero": zero.get("below_zero"),
                "stage": stage.get("stage"),
            }
        )
    return out


def main() -> dict:
    loader = DailyBarLoader()
    results = {}
    records: list[dict] = []
    skipped: dict[str, str] = {}

    for code in SYMBOLS:
        try:
            bars = loader.load(code, START, END)
        except DataUnavailable as exc:
            skipped[code] = str(exc)
            continue
        if len(bars) < MIN_BARS:
            skipped[code] = f"bars={len(bars)} < {MIN_BARS}"
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        res = analyze(bars, ChanParams())
        results[res.symbol] = res
        records.extend(signal_records(res))
    loader.close()

    cfg = PortfolioConfig()
    portfolio = run_portfolio(results, cfg)
    bench = equal_weight_benchmark(results, cfg.initial_cash)

    groups = {
        "all_buy_signals": records,
        "touched_true": [r for r in records if r["touched"] is True],
        "touched_false": [r for r in records if r["touched"] is False],
        "touched_unavailable": [r for r in records if r["touched"] is None],
        "below_zero_true": [r for r in records if r["below_zero"] is True],
        "below_zero_false": [r for r in records if r["below_zero"] is False],
    }
    for stage in ("startup", "main_up", "pullback", "divergence", "unclear"):
        groups[f"stage_{stage}"] = [r for r in records if r["stage"] == stage]

    by_type = {t: [r for r in records if r["type"] == t] for t in BUY_TYPES}

    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "source": "quantaxis.stock_day",
            "adj_mode": "raw",
            "window": [START, END],
            "horizon_bars": HORIZON,
            "min_bars": MIN_BARS,
            "symbols_requested": len(SYMBOLS),
            "symbols_analyzed": len(results),
            "symbols_skipped": skipped,
            "sample_note": "信号级为 in-sample 描述性频率，未做样本外验证，不构成收益承诺",
        },
        "portfolio": {
            "metrics": portfolio.to_dict(),
            "benchmark": bench.to_dict() if hasattr(bench, "to_dict") else bench,
        },
        "signal_level": {
            "overall": _bucket(records),
            "by_type": {k: _bucket(v) for k, v in by_type.items()},
            "by_obs": {k: _bucket(v) for k, v in groups.items()},
            "pullback_status": dict(
                sorted(
                    defaultdict(int, {
                        str(r["pullback_status"]): sum(
                            1 for x in records if str(x["pullback_status"]) == str(r["pullback_status"])
                        )
                        for r in records
                    }).items()
                )
            ),
        },
        "gates": {
            "touched": _verdict(
                [r for r in records if r["touched"] is not None],
                lambda r: r["touched"] is True,
                "pullback_zero.touched",
            ),
            "below_zero": _verdict(records, lambda r: r["below_zero"] is True,
                                   "zero_axis.below_zero"),
        },
    }
    return report


def _pct(value) -> str:
    return "—" if value is None else f"{value:+.2%}"


def to_markdown(report: dict) -> str:
    scope = report["scope"]
    lines = [
        "# 0 轴观测字段分组胜率（B1 标定）",
        "",
        f"- 生成：{report['generated']}",
        f"- 数据：`{scope['source']}`（`adj_mode={scope['adj_mode']}`），{scope['window'][0]} ~ {scope['window'][1]}",
        f"- 标的：请求 {scope['symbols_requested']}，可用 {scope['symbols_analyzed']}",
        f"- Horizon：{scope['horizon_bars']} 根 bar（确认日收盘 → N 根后收盘）",
        f"- 口径提醒：{scope['sample_note']}",
        "",
        "## 组合级（实际成交回合）",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
    ]
    m = report["portfolio"]["metrics"]
    for key in ("total_return", "max_drawdown", "round_trips", "win_rate",
                "profit_factor", "exposure_ratio", "avg_positions"):
        lines.append(f"| {key} | {m.get(key)} |")
    bench = report["portfolio"].get("benchmark") or {}
    if bench:
        lines.append(f"| benchmark_total_return（等权买入持有） | {bench.get('total_return')} |")

    lines += ["", "## 预登记闸门（任一不通过 → 不进入 B2 过滤）", "",
              "| 字段 | 样本 | 月数 | 早期胜率 | 后期胜率 | AUC | AUC 95% CI | edge | edge 95% CI | 结论 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- | --- |"]
    for key, item in report.get("gates", {}).items():
        auc = item.get("auc") or {}
        edge = item.get("edge") or {}
        lines.append(
            f"| {item['name']} | {item.get('samples')} | {item.get('months')} | "
            f"{_pct(item.get('win_rate_early'))} | {_pct(item.get('win_rate_late'))} | "
            f"{auc.get('auc')} | {auc.get('auc_ci95')} | {_pct(edge.get('edge'))} | "
            f"{edge.get('edge_ci95')} | **{item.get('verdict')}** |"
        )
    lines += ["", "闸门明细（True=通过）：", ""]
    for key, item in report.get("gates", {}).items():
        for name, ok in (item.get("checks") or {}).items():
            lines.append(f"- `{item['name']}` · `{name}` → {ok}")

    lines += ["", "## 信号级分组（in-sample 描述性）", "",
              "| 分组 | 样本 | 胜率 | 95% CI | 均值收益 | 中位收益 | 平均 MAE |",
              "| --- | ---: | ---: | --- | ---: | ---: | ---: |"]
    for name, item in report["signal_level"]["by_obs"].items():
        if item.get("status") != "available":
            lines.append(f"| {name} | 0 | — | — | — | — | — |")
            continue
        ci = item["win_rate_ci95"]
        lines.append(
            f"| {name} | {item['samples']} | {item['win_rate']:.2%} | "
            f"[{ci[0]:.2%}, {ci[1]:.2%}] | {item['mean_return']:+.2%} | "
            f"{item['median_return']:+.2%} | {item['avg_mae']:+.2%} |"
        )

    lines += ["", "## 按买点类型", "",
              "| 类型 | 样本 | 胜率 | 95% CI | 均值收益 |",
              "| --- | ---: | ---: | --- | ---: |"]
    for name, item in report["signal_level"]["by_type"].items():
        if item.get("status") != "available":
            lines.append(f"| {name} | 0 | — | — | — |")
            continue
        ci = item["win_rate_ci95"]
        lines.append(
            f"| {name} | {item['samples']} | {item['win_rate']:.2%} | "
            f"[{ci[0]:.2%}, {ci[1]:.2%}] | {item['mean_return']:+.2%} |"
        )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    stamp = date.today().strftime("%Y%m%d")
    out = pathlib.Path(__file__).resolve().parent
    (out / f"obs_validation_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"obs_validation_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
