"""D5：连续 60 个交易日的模拟盘运行（本地台账 + 逐日对账）。

做法
----
1. 取最近 60 个交易日，``paper.simulate`` 从空账户连续运行（不重置、不中断）；
2. 每个交易日收盘时记录**次日委托**（引擎实际 pending 状态）；
3. 次日核对：每个委托要么成交、要么有明确拒单原因（涨跌停/资金/仓位/停牌）；
   既未成交也无原因的记为 ``missing``，无委托却成交的记为 ``unexpected``；
4. 输出台账与逐日对账结果，``missing``/``unexpected`` 必须为 0 才算通过。

只读：输出 ``doc/chan/cases/paper_d5_YYYYMMDD.{json,md}``。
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
WINDOW = 60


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
    window = calendar[-WINDOW:]
    start_day = window[0]

    snapshots = {}

    def on_close(day, state):
        snapshots[day] = state

    cfg = tuned_portfolio()
    out = simulate(results, cfg, start=start_day, on_close=on_close)

    trades_by_day = {}
    for trade in out["trades"]:
        trades_by_day.setdefault(trade.dt.date(), []).append(trade)
    rejections_by_day = {}
    for item in out["rejections"]:
        rejections_by_day.setdefault(date.fromisoformat(item["dt"]), []).append(item)

    days = []
    total_missing = 0
    total_unexpected = 0
    for day in window[:-1]:
        state = snapshots.get(day, {"orders": []})
        planned = {(o["symbol"], o["side"]) for o in state["orders"]}
        next_day = window[window.index(day) + 1]
        executed = {(t.symbol, t.side) for t in trades_by_day.get(next_day, [])}
        rejected = {
            (r["symbol"], r["side"]) for r in rejections_by_day.get(next_day, [])
        }
        explained = executed | rejected
        missing = sorted(planned - explained)
        unexpected = sorted(executed - planned)
        total_missing += len(missing)
        total_unexpected += len(unexpected)
        days.append(
            {
                "close": day.isoformat(),
                "fill_day": next_day.isoformat(),
                "planned": len(planned),
                "executed": len(executed),
                "rejected": len(rejected),
                "missing": [list(x) for x in missing],
                "unexpected": [list(x) for x in unexpected],
                "cash": round(state.get("cash", 0.0), 4),
                "equity": state.get("equity"),
                "positions": len(state.get("holdings", [])),
            }
        )

    passed = total_missing == 0 and total_unexpected == 0
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": start_day.isoformat(),
            "end": window[-1].isoformat(),
            "trading_days": len(window),
            "symbols": len(results),
            "run_id": out["run_id"],
            "digest": out["digest"],
        },
        "status": "pass" if passed else "fail",
        "summary": {
            "trades": len(out["trades"]),
            "rejections": len(out["rejections"]),
            "missing_total": total_missing,
            "unexpected_total": total_unexpected,
            "final_equity": out["equity"][-1] if out["equity"] else None,
            "total_return": round(out["equity"][-1] / out["equity"][0] - 1, 6)
            if out["equity"] else None,
        },
        "days": days,
    }


def to_markdown(rep: dict) -> str:
    scope, summary = rep["scope"], rep["summary"]
    lines = [
        "# D5：连续 60 个交易日模拟盘运行",
        "",
        f"- 生成：{rep['generated']}",
        f"- 窗口：{scope['start']} ~ {scope['end']}（{scope['trading_days']} 个交易日，{scope['symbols']} 只）",
        f"- `run_id`：`{scope['run_id']}`；`digest`：`{scope['digest'][:16]}…`",
        f"- 结论：**{rep['status'].upper()}**",
        "",
        "| 指标 | 值 |",
        "| --- | ---: |",
        f"| 成交笔数 | {summary['trades']} |",
        f"| 拒单 | {summary['rejections']} |",
        f"| 未成交且无原因（missing） | **{summary['missing_total']}** |",
        f"| 无委托却成交（unexpected） | **{summary['unexpected_total']}** |",
        f"| 期末权益 | {summary['final_equity']} |",
        f"| 区间收益 | {summary['total_return']:+.2%} |",
        "",
        "## 逐日（前 15 天）",
        "",
        "| 收盘 | 成交日 | 委托 | 成交 | 拒单 | missing | 持仓 | 权益 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in rep["days"][:15]:
        lines.append(
            f"| {item['close']} | {item['fill_day']} | {item['planned']} | "
            f"{item['executed']} | {item['rejected']} | {len(item['missing'])} | "
            f"{item['positions']} | {item['equity']} |"
        )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"paper_d5_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"paper_d5_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
