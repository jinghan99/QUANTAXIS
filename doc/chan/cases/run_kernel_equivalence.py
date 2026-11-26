"""Wave 6：共享撮合内核等价性（只读）。

验证三件事：
1. ``run_portfolio`` 与 ``paper.simulate`` 在**真实行情**上逐笔一致；
2. ``simulate`` 分段运行（``end=mid`` + ``start=mid+1, resume=account``）
   与一次性运行逐笔一致（账户续跑有效）；
3. 报告内核版本与参数哈希，便于回溯。

输出 ``doc/chan/cases/kernel_equivalence_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import pathlib
import sys
import types
from datetime import date, datetime, timedelta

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

from run_c3_debias import LISTED_SAMPLE, MIN_BARS, START  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.paper import simulate  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)
from QUANTAXIS.QAStrategy.chan.stream import maybe_stream_results  # noqa: E402

LIMIT = 20


def key(trade):
    return (
        trade.dt.isoformat(),
        trade.side,
        trade.shares,
        round(trade.price, 6),
        trade.reason,
        trade.symbol,
    )


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = [(market_of(c), c) for c in LISTED_SAMPLE[:LIMIT]]
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    params = trading_params()
    results = {}
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < MIN_BARS:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[symbol] = analyze(bars, params)
    results, superseded = maybe_stream_results(results, params)

    cfg = tuned_portfolio()
    reference = run_portfolio(results, cfg)
    dry = simulate(results, cfg)

    ref_keys = [key(t) for t in reference.trades]
    dry_keys = [key(t) for t in dry["trades"]]
    mismatch = [
        {"index": i, "portfolio": a, "paper": b}
        for i, (a, b) in enumerate(zip(ref_keys, dry_keys)) if a != b
    ]

    # 分段续跑：在中间交易日切开
    dates = reference.dates
    mid = dates[len(dates) // 2]
    first = simulate(results, cfg, end=mid)
    second = simulate(results, cfg, start=mid + timedelta(days=1),
                       resume=first["account"])
    split_keys = [key(t) for t in first["trades"] + second["trades"]]
    split_mismatch = [
        {"index": i, "full": a, "split": b}
        for i, (a, b) in enumerate(zip(ref_keys, split_keys)) if a != b
    ]

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "symbols": len(results),
            "start": START,
            "end": end,
            "split_on": mid.isoformat(),
            "params_hash": params.params_hash(),
            "b1_mode": params.b1_mode,
            "persistence": "incremental" if superseded is not None else "final",
            "config": "tuned_portfolio()",
        },
        "portfolio_vs_paper": {
            "portfolio_trades": len(ref_keys),
            "paper_trades": len(dry_keys),
            "mismatches": len(mismatch),
            "first_mismatches": mismatch[:5],
            "final_equity_equal": reference.equity[-1] == dry["equity"][-1],
            "equity_series_equal": reference.equity == dry["equity"],
        },
        "resume_split": {
            "full_trades": len(ref_keys),
            "split_trades": len(split_keys),
            "mismatches": len(split_mismatch),
            "first_mismatches": split_mismatch[:5],
            "first_leg_account": {
                "cash": first["account"]["cash"],
                "holdings": len(first["account"]["holdings"]),
                "pending_orders": len(first["pending_orders"]),
            },
        },
        "verdict": {
            "kernel_single_implementation": not mismatch,
            "resume_equivalent": not split_mismatch,
        },
    }


def to_markdown(rep: dict) -> str:
    scope = rep["scope"]
    kp = rep["portfolio_vs_paper"]
    rs = rep["resume_split"]
    kernel_ok = kp["mismatches"] == 0
    resume_ok = rs["mismatches"] == 0
    lines = [
        "# Wave 6 · 共享撮合内核等价性",
        "",
        f"- 生成：{rep['generated']}",
        f"- 范围：{scope['symbols']} 只，{scope['start']} ~ {scope['end']}；"
        f"参数 `{scope['params_hash']}`，b1_mode=`{scope['b1_mode']}`，"
        f"口径 {scope['persistence']}",
        f"- 配置：{scope['config']}",
        "",
        "| 检查 | 结果 |",
        "| --- | :---: |",
        f"| portfolio vs paper 成交数（{kp['portfolio_trades']} / {kp['paper_trades']}） | "
        + ("✅ 逐笔一致" if kernel_ok else f"❌ {kp['mismatches']} 处差异") + " |",
        f"| 净值序列完全相等 | " + ("✅" if kp["equity_series_equal"] else "❌") + " |",
        f"| 分段续跑（切点 {scope['split_on']}，{rs['split_trades']} 笔） | "
        + ("✅ 与一次性运行一致" if resume_ok else f"❌ {rs['mismatches']} 处差异") + " |",
        "",
        "- 结论：" + ("共享内核与续跑均通过" if kernel_ok and resume_ok else "存在差异，见 JSON"),
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"kernel_equivalence_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"kernel_equivalence_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
