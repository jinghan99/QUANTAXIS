"""独立频率前向检验：在 60min 数据上执行 tuned_v1 组合策略。

- 数据：2026-09-01 ~ 2026-11-10 的 60min（约 2 个月，覆盖不全）
- 配置：`tuned_portfolio()`（10 仓、5% 参与率、0.10 冲击、8% 移动止损、T+1）
- 输出：绩效、逐笔交易清单、基准对比

只读数据库；输出 ``forward60_YYYYMMDD.json/.md``。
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
from QUANTAXIS.QAStrategy.chan.portfolio import equal_weight_benchmark, run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_portfolio  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.spec import current_spec  # noqa: E402

START, END = "2026-09-01", "2026-11-10"


def pairs(pr):
    """按标的配对买卖，生成可复核交易清单。"""
    open_buy = {}
    rows = []
    pnl_idx = 0
    pnls = list(pr.realized_pnls)
    for t in pr.trades:
        if t.side == "buy":
            open_buy[t.signal_uid] = t
            continue
        buy = open_buy.pop(t.signal_uid, None)
        pnl = pnls[pnl_idx] if pnl_idx < len(pnls) else 0.0
        pnl_idx += 1
        rows.append(
            {
                "symbol": t.symbol,
                "entry": buy.dt.isoformat(sep=" ") if buy else None,
                "entry_price": round(buy.price, 4) if buy else None,
                "exit": t.dt.isoformat(sep=" "),
                "exit_price": round(t.price, 4),
                "shares": t.shares,
                "pnl": round(pnl, 2),
                "reason": t.reason,
            }
        )
    return rows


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
        results[sym] = eng.analyze(bars)
        results[sym].symbol = sym
    loader.close()

    if not results:
        raise SystemExit("无可用 60min 数据")

    pr = run_portfolio(results, tuned_portfolio())
    bench = equal_weight_benchmark(results)
    trades = pairs(pr)

    report = {
        "generated": date.today().isoformat(),
        "spec": current_spec(),
        "data": {"freq": "60min", "range": [START, END], "symbols": len(results),
                 "failed": failed},
        "metrics": pr.to_dict(),
        "benchmark": {
            "total_return": round(bench.total_return, 6),
            "max_drawdown": round(bench.max_drawdown, 6),
        },
        "trades": trades,
        "signal_counts": {
            t: sum(1 for r in results.values() for s in r.signals if s.type == t)
            for t in ("B1", "B2", "B3", "S1", "S2", "S3")
        },
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"forward60_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"forward60_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps({"metrics": report["metrics"], "benchmark": report["benchmark"],
                      "trades": len(trades), "signals": report["signal_counts"]},
                     ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    m = rep["metrics"]
    lines = [
        "# 60min 独立频率前向检验",
        "",
        f"- 生成：{rep['generated']}",
        f"- 规格：{rep['spec']['id']}，params_hash `{rep['spec']['params_hash']}`",
        f"- 数据：{rep['data']['freq']} {rep['data']['range'][0]} ~ {rep['data']['range'][1]}，"
        f"标的 {rep['data']['symbols']}（失败 {rep['data']['failed']}）",
        f"- 基准（等权买入持有）：{rep['benchmark']['total_return']:.2%}",
        "",
        "## 绩效",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 总收益 | {m['total_return']:.2%} |",
        f"| 最大回撤 | {m['max_drawdown']:.2%} |",
        f"| Calmar | {m['calmar']} |",
        f"| 回合数 | {m['round_trips']} |",
        f"| 胜率 | {m['win_rate']:.1%} |",
        f"| 平均持仓数 | {m['avg_positions']} |",
        f"| 拒绝委托 | {m['rejections']} |",
        "",
        "## 信号",
        "",
        "| 类型 | 数量 |",
        "|---|---|",
    ]
    for k, v in rep["signal_counts"].items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 交易清单（前 50 笔）", "",
              "| 标的 | 入场 | 入场价 | 离场 | 离场价 | 股数 | 盈亏 | 原因 |",
              "|---|---|---|---|---|---|---|---|"]
    for t in rep["trades"][:50]:
        lines.append(
            f"| {t['symbol']} | {t['entry']} | {t['entry_price']} | {t['exit']} | "
            f"{t['exit_price']} | {t['shares']} | {t['pnl']} | {t['reason']} |"
        )
    lines += ["", "> 60min 数据仅约 2 个月且覆盖不全，结果仅作独立频率的可复核样例，不作为有效性结论。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
