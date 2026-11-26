"""Wave 4：预登记确认（sealed window，一次性闸门）。

纪律
----
1. 假设、参数口径、判定阈值在**看结果之前**写死在 ``PRE_REG``，并计算 ``spec_hash``；
2. 运行后只允许读取一次结论；不得据此回头调参；
3. 若封存窗口在旧口径下已被查看过，必须在报告中标注「已非纯净留出」。

判定（全部满足才 pass）
----------------------
- G1：封存窗口组合**日超额**均值 > 0；
- G2：该超额月份块 bootstrap 95% 区间下界 > 0；
- G3：封存窗口回合数 ≥ 20（样本量门槛）；
- G4：Holm 校正后 p < 0.05。

用法：``QA_PERSISTENCE=incremental python doc/chan/cases/run_confirmation.py --limit 0``
输出：``doc/chan/cases/confirmation_YYYYMMDD[_incremental].{json,md}``
"""
from __future__ import annotations

import argparse
import hashlib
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
from run_cluster_stats import round_trips  # noqa: E402
from run_portfolio_stats import equal_weight_benchmark  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.metrics import (  # noqa: E402
    daily_returns,
    holm_bonferroni,
    information_ratio,
    monthly_block_bootstrap,
)
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)
from QUANTAXIS.QAStrategy.chan.stream import (  # noqa: E402
    maybe_stream_results,
    output_suffix,
)

SEALED_START = "2025-11-14"
MIN_SEALED_TRADES = 20
ALPHA = 0.05

PRE_REG = {
    "spec_version": "w4-2026-11-15",
    "frozen_at": "2026-11-15",
    "strategy_id": "chan",
    "params": "trading_params()（zs_basis=bi，b1_mode 由 QA_B1_MODE 决定，本次记录实际值）",
    "portfolio": "tuned_portfolio()",
    "persistence": "incremental（流式信号簿）",
    "sealed_start": SEALED_START,
    "universe": "当前样本 30 只 + 有行情的归档代码",
    "benchmark": "同池等权买入持有",
    "primary_hypothesis": "封存窗口组合日超额均值 > 0",
    "gates": {
        "G1": "封存窗口日超额均值 > 0",
        "G2": "月份块 bootstrap 95% 区间下界 > 0",
        "G3": f"封存窗口回合数 >= {MIN_SEALED_TRADES}",
        "G4": f"Holm-Bonferroni 校正后 p < {ALPHA}",
    },
    "notes": [
        "封存窗口 2025-11-14 起曾在旧（事后结构）口径下查看一次，本报告为口径修正后的重跑，已非纯净留出",
        "任何门禁失败即视为未通过，不得回头调参后再报同一窗口",
    ],
}


def spec_hash() -> str:
    payload = json.dumps(PRE_REG, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def build_universe(loader, limit: int) -> list[tuple[str, str]]:
    pairs = [(market_of(c), c) for c in LISTED_SAMPLE]
    if limit <= 0:
        seen = set(pairs)
        for pair in archived_symbols(loader):
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)
        return pairs
    return pairs[:limit]


def main(limit: int) -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = build_universe(loader, limit)
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    params = trading_params()
    results, skipped = {}, []
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < MIN_BARS:
            skipped.append(symbol)
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[symbol] = analyze(bars, params)
    results, superseded = maybe_stream_results(results, params)

    # 基准固定为「当前样本 30 只」等权（与 run_portfolio_stats 一致）
    listed = {f"{market_of(c)}{c}" for c in LISTED_SAMPLE}
    closes = {
        symbol: {bar.dt.date(): bar.close for bar in results[symbol].bars_raw}
        for symbol in sorted(s for s in results if s in listed)
    }

    pf = run_portfolio(results, tuned_portfolio())
    port = daily_returns(pf.equity)
    dates = pf.dates[1:]
    bench = equal_weight_benchmark(pf.dates, closes)
    n = min(len(port), len(bench), len(dates))
    port, bench, dates = port[-n:], bench[-n:], dates[-n:]

    sealed = [
        (d, p - b) for d, p, b in zip(dates, port, bench)
        if d.isoformat() >= SEALED_START
    ]
    sealed_dates = [d for d, _ in sealed]
    sealed_excess = [e for _, e in sealed]
    trips = round_trips(pf.trades)
    sealed_trades = [t for t in trips if t["date"].isoformat() >= SEALED_START]

    boot = monthly_block_bootstrap(sealed_dates, sealed_excess, seed=20261115)
    info = information_ratio(sealed_excess)

    gates = {
        "G1": bool(sealed_excess) and (sum(sealed_excess) / len(sealed_excess)) > 0,
        "G2": boot.get("status") == "available" and (boot.get("ci_low") or 0) > 0,
        "G3": len(sealed_trades) >= MIN_SEALED_TRADES,
        "G4": False,  # 待 Holm 计算后回填
    }
    raw_p = boot.get("p_one_sided")
    if raw_p is not None:
        gates["G4"] = holm_bonferroni([raw_p])[0] < ALPHA

    passed = all(gates.values())
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "spec": PRE_REG,
        "spec_hash": spec_hash(),
        "params_hash": params.params_hash(),
        "b1_mode": params.b1_mode,
        "persistence": {
            "mode": "incremental" if superseded is not None else "final",
            "superseded_signals": sum(superseded.values()) if superseded else 0,
        },
        "scope": {
            "start": START,
            "end": end,
            "sealed_start": SEALED_START,
            "symbols_requested": len(pairs),
            "symbols_analyzed": len(results),
            "skipped": len(skipped),
            "limit": limit,
        },
        "sealed": {
            "trading_days": len(sealed_excess),
            "trade_count": len(sealed_trades),
            "mean_daily_excess": round(sum(sealed_excess) / len(sealed_excess), 8)
            if sealed_excess else None,
            "annualized_excess": info.get("annualized_excess"),
            "information_ratio": info.get("information_ratio"),
            "bootstrap": boot,
            "win_rate": round(
                sum(1 for t in sealed_trades if (t["return_pct"] or 0) > 0)
                / len(sealed_trades), 4
            ) if sealed_trades else None,
        },
        "gates": gates,
        "passed": passed,
        "verdict": "pass" if passed else "fail",
    }


def to_markdown(rep: dict) -> str:
    s = rep["sealed"]
    boot = s["bootstrap"] or {}
    ci = boot.get("annualized_ci") or [None, None]

    def _pct(v):
        return "—" if v is None else f"{v:+.2%}"

    lines = [
        "# Wave 4 · 预登记确认（封存窗口）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 规格哈希：`{rep['spec_hash']}`（冻结于 {rep['spec']['frozen_at']}）",
        f"- 参数哈希：`{rep['params_hash']}`，b1_mode=`{rep['b1_mode']}`",
        f"- 口径：{rep['persistence']['mode']}（改写信号 {rep['persistence']['superseded_signals']} 个）",
        f"- 封存起点：{rep['scope']['sealed_start']}；股票池 {rep['scope']['symbols_analyzed']} 只",
        "",
        "## 结果",
        "",
        f"- 封存窗口交易日：{s['trading_days']}",
        f"- 交易回合：{s['trade_count']}，胜率：{_pct(s['win_rate']).replace('+', '')}",
        f"- 日超额均值：{_pct(s['mean_daily_excess'])}／日 → 年化 {_pct(s['annualized_excess'])}",
        f"- 信息比率：{s['information_ratio']}",
        f"- 月份块 bootstrap 95% 年化区间：[{_pct(ci[0])}, {_pct(ci[1])}]"
        f"（{boot.get('months', '—')} 个月簇，p={boot.get('p_one_sided', '—')}）",
        "",
        "## 门禁",
        "",
        "| 门禁 | 判定 |",
        "| --- | :---: |",
    ]
    for key, label in (
        ("G1", "日超额均值 > 0"),
        ("G2", "bootstrap 下界 > 0"),
        ("G3", f"回合数 ≥ {MIN_SEALED_TRADES}"),
        ("G4", "Holm 校正后 p < 0.05"),
    ):
        lines.append(f"| {key} {label} | {'✅' if rep['gates'][key] else '❌'} |")
    lines += ["", f"**结论：{rep['verdict'].upper()}**", "", "纪律说明："]
    lines += [f"- {n}" for n in rep["spec"]["notes"]]
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="0=全池（默认）")
    args = parser.parse_args()
    rep = main(args.limit)
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d") + output_suffix()
    (out / f"confirmation_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"confirmation_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
