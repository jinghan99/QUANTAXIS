"""60min 独立频率失败归因。

对 tuned_v1 在 60min 上的每一笔交易拆解：

- 入场滞后：`dt_confirm - dt` 的 bar 数；
- 持仓期 MFE / MAE（最大有利/不利偏移）；
- 离场原因（信号 / 移动止损）与持仓 bar 数；
- 反事实：放宽止损（15%/25%）、关闭止损、改用“段确认”入场。

只读数据库；输出 ``diag60_YYYYMMDD.json/.md``。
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
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig, run_portfolio  # noqa: E402

START, END = "2026-09-01", "2026-11-10"


def cfg(trail: float = 0.08, participation: float = 0.05, impact: float = 0.10) -> PortfolioConfig:
    return PortfolioConfig(
        max_positions=10, max_participation=participation,
        impact_coef=impact, trail_pct=trail,
    )


def trade_stats(pr, results):
    """逐笔拆解：入场滞后、MFE/MAE、持仓 bar、离场原因。"""
    bars_by_symbol = {sym: {b.dt: i for i, b in enumerate(res.bars_raw)} for sym, res in results.items()}
    sig_by_uid = {s.uid: s for res in results.values() for s in res.signals}
    open_buy = {}
    out = []
    pnl_idx = 0
    pnls = list(pr.realized_pnls)
    for t in pr.trades:
        if t.side == "buy":
            open_buy[t.signal_uid] = t
            continue
        buy = open_buy.pop(t.signal_uid, None)
        if buy is None:
            continue
        sym = t.symbol
        res = results[sym]
        idx = bars_by_symbol[sym]
        i0, i1 = idx.get(buy.dt), idx.get(t.dt)
        pnl = pnls[pnl_idx] if pnl_idx < len(pnls) else 0.0
        pnl_idx += 1
        sig = sig_by_uid.get(t.signal_uid)
        lag = None
        if sig is not None and sig.dt_confirm is not None:
            a, b = idx.get(sig.dt), idx.get(sig.dt_confirm)
            if a is not None and b is not None:
                lag = b - a
        mfe = mae = None
        hold = None
        if i0 is not None and i1 is not None and i1 >= i0:
            window = res.bars_raw[i0 : i1 + 1]
            hold = len(window)
            hi = max(b.high for b in window)
            lo = min(b.low for b in window)
            mfe = round(hi / buy.price - 1, 6)
            mae = round(lo / buy.price - 1, 6)
        out.append(
            {
                "symbol": sym,
                "type": sig.type if sig else "",
                "entry": buy.dt.isoformat(sep=" "),
                "exit": t.dt.isoformat(sep=" "),
                "pnl": round(pnl, 2),
                "lag_bars": lag,
                "hold_bars": hold,
                "mfe": mfe,
                "mae": mae,
                "reason": t.reason,
            }
        )
    return out


def summary(rows):
    if not rows:
        return {}
    wins = [r for r in rows if r["pnl"] > 0]
    stopped = [r for r in rows if r["reason"] == "stop_loss"]
    lags = [r["lag_bars"] for r in rows if r["lag_bars"] is not None]
    holds = [r["hold_bars"] for r in rows if r["hold_bars"]]
    return {
        "trades": len(rows),
        "win_rate": round(len(wins) / len(rows), 4),
        "stop_share": round(len(stopped) / len(rows), 4),
        "median_lag_bars": statistics.median(lags) if lags else None,
        "median_hold_bars": statistics.median(holds) if holds else None,
        "median_mfe": statistics.median([r["mfe"] for r in rows if r["mfe"] is not None]) if rows else None,
        "median_mae": statistics.median([r["mae"] for r in rows if r["mae"] is not None]) if rows else None,
        "stop_mae_median": statistics.median([r["mae"] for r in stopped]) if stopped else None,
        "stop_mfe_median": statistics.median([r["mfe"] for r in stopped]) if stopped else None,
    }


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    raw = {}
    for sym in symbols:
        try:
            bars = loader.load_min(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(bars) >= 100:
            raw[sym] = bars
    loader.close()

    def analyze_all(params: ChanParams) -> dict:
        eng = ChanEngine(params)
        out = {}
        for sym, bars in raw.items():
            for i, b in enumerate(bars):
                b.idx = i
            res = eng.analyze(bars)
            res.symbol = sym
            out[sym] = res
        return out

    base_params = ChanParams(zs_basis="bi")
    results_bo = analyze_all(base_params)
    pr = run_portfolio(results_bo, cfg(0.08))
    rows_bo = trade_stats(pr, results_bo)

    # 反事实：放宽/关闭止损
    pr15 = run_portfolio(results_bo, cfg(0.15))
    pr25 = run_portfolio(results_bo, cfg(0.25))
    pr_no = run_portfolio(results_bo, cfg(1.0))

    # 反事实：改用段确认（更晚入场）
    seg_params = base_params.replace(confirm_mode="segment")
    results_seg = analyze_all(seg_params)
    pr_seg = run_portfolio(results_seg, cfg(0.08))
    rows_seg = trade_stats(pr_seg, results_seg)

    # 期末未平仓
    held = {}
    for t in pr.trades:
        held[t.symbol] = held.get(t.symbol, 0) + (t.shares if t.side == "buy" else -t.shares)
    open_positions = {s: q for s, q in held.items() if q > 0}

    # 覆盖率
    covered = sum(1 for r in results_bo.values() if r.signals)
    report = {
        "generated": date.today().isoformat(),
        "data": {"range": [START, END], "symbols": len(raw), "with_signals": covered},
        "open_positions": {"count": len(open_positions), "shares": open_positions},
        "baseline": {
            "metrics": pr.to_dict(),
            "detail": summary(rows_bo),
            "trades": rows_bo,
        },
        "segment_confirm": {
            "metrics": pr_seg.to_dict(),
            "detail": summary(rows_seg),
            "trades": rows_seg[:20],
        },
        "counterfactual": {
            "trail_15": pr15.to_dict(),
            "trail_25": pr25.to_dict(),
            "no_stop": pr_no.to_dict(),
        },
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"diag60_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"diag60_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps({
        "baseline": report["baseline"]["detail"],
        "segment": report["segment_confirm"]["detail"],
        "trail15": report["counterfactual"]["trail_15"]["total_return"],
        "trail25": report["counterfactual"]["trail_25"]["total_return"],
        "no_stop": report["counterfactual"]["no_stop"]["total_return"],
    }, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    b = rep["baseline"]
    d = b["detail"]
    s = rep["segment_confirm"]["detail"]
    c = rep["counterfactual"]
    lines = [
        "# 60min 独立频率失败归因",
        "",
        f"- 生成：{rep['generated']}",
        f"- 数据：{rep['data']['range'][0]} ~ {rep['data']['range'][1]}，"
        f"标的 {rep['data']['symbols']}（有信号 {rep['data']['with_signals']}）",
        "",
        "## 基线（breakout + 8% 移动止损）",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 回合 | {d.get('trades')} |",
        f"| 胜率 | {d.get('win_rate')} |",
        f"| 止损离场占比 | {d.get('stop_share')} |",
        f"| 期末未平仓 | {rep['open_positions']['count']} 个 |",
        f"| 入场滞后（中位 bar） | {d.get('median_lag_bars')} |",
        f"| 持仓（中位 bar） | {d.get('median_hold_bars')} |",
        f"| MFE 中位 | {d.get('median_mfe')} |",
        f"| MAE 中位 | {d.get('median_mae')} |",
        f"| 止损单 MAE 中位 | {d.get('stop_mae_median')} |",
        f"| 止损单 MFE 中位 | {d.get('stop_mfe_median')} |",
        "",
        "## 反事实",
        "",
        "| 方案 | 总收益 | 回撤 | 回合 | 胜率 |",
        "|---|---|---|---|---|",
        f"| 8% 移动止损（基线） | {b['metrics']['total_return']:.2%} | "
        f"{b['metrics']['max_drawdown']:.2%} | {b['metrics']['round_trips']} | {b['metrics']['win_rate']:.1%} |",
        f"| 15% 移动止损 | {c['trail_15']['total_return']:.2%} | "
        f"{c['trail_15']['max_drawdown']:.2%} | {c['trail_15']['round_trips']} | {c['trail_15']['win_rate']:.1%} |",
        f"| 25% 移动止损 | {c['trail_25']['total_return']:.2%} | "
        f"{c['trail_25']['max_drawdown']:.2%} | {c['trail_25']['round_trips']} | {c['trail_25']['win_rate']:.1%} |",
        f"| 关闭止损 | {c['no_stop']['total_return']:.2%} | "
        f"{c['no_stop']['max_drawdown']:.2%} | {c['no_stop']['round_trips']} | {c['no_stop']['win_rate']:.1%} |",
        f"| 段确认入场 | {rep['segment_confirm']['metrics']['total_return']:.2%} | "
        f"{rep['segment_confirm']['metrics']['max_drawdown']:.2%} | "
        f"{rep['segment_confirm']['metrics']['round_trips']} | {rep['segment_confirm']['metrics']['win_rate']:.1%} |",
        "",
        "## 逐笔（基线）",
        "",
        "| 标的 | 类型 | 入场 | 离场 | 盈亏 | 滞后bar | 持仓bar | MFE | MAE | 原因 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in b["trades"][:30]:
        lines.append(
            f"| {r['symbol']} | {r['type']} | {r['entry']} | {r['exit']} | {r['pnl']} | "
            f"{r['lag_bars']} | {r['hold_bars']} | {r['mfe']} | {r['mae']} | {r['reason']} |"
        )
    lines += ["", "> 样本仅约 2 个月且数据仍在采集，结论只用于形成改进假设。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
