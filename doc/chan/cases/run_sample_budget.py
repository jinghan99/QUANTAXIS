"""样本充足性预算（只读）：回答「单股样本什么时候才能满足」。

口径
----
对每只标的，统计**已确认 + 已走完 horizon** 的买点（``B1/B2/B3``，``dt_confirm`` 有效），
得到「每年同方向信号数」；再按目标样本量反推所需年数。

输出 ``doc/chan/cases/sample_budget_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import pathlib
import statistics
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

from run_c3_debias import LISTED_SAMPLE, MIN_BARS, START  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import trading_params  # noqa: E402

BUY_TYPES = ("B1", "B2", "B3")
HORIZONS = (1, 3, 5, 10, 20)
TARGETS = (20, 30, 50)


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = [(market_of(c), c) for c in LISTED_SAMPLE]
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    params = trading_params()
    rows = []
    for market, code in pairs:
        symbol = f"{market}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < MIN_BARS:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        result = analyze(bars, params)
        index = {b.dt.date(): i for i, b in enumerate(bars)}
        span_years = (bars[-1].dt.date() - bars[0].dt.date()).days / 365.25
        row = {"symbol": symbol, "span_years": round(span_years, 2),
               "horizons": {}}
        for horizon in HORIZONS:
            usable = 0
            for signal in result.signals:
                if signal.type not in BUY_TYPES or signal.dt_confirm is None:
                    continue
                idx = index.get(signal.dt_confirm.date())
                if idx is None or idx + horizon >= len(bars):
                    continue
                usable += 1
            row["horizons"][str(horizon)] = usable
        rows.append(row)

    per_year = {}
    for horizon in HORIZONS:
        counts = [r["horizons"][str(horizon)] for r in rows]
        rate = statistics.median(
            c / r["span_years"] for c, r in zip(counts, rows) if r["span_years"] > 0
        )
        per_year[str(horizon)] = {
            "median_signals": statistics.median(counts),
            "median_per_year": round(rate, 2),
            "years_needed": {
                str(t): (round(t / rate, 1) if rate > 0 else None) for t in TARGETS
            },
            "symbols_ge_20": sum(1 for c in counts if c >= 20),
        }

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"symbols": len(rows), "start": START, "end": end,
                  "params_hash": params.params_hash(), "b1_mode": params.b1_mode},
        "per_year": per_year,
        "targets": list(TARGETS),
        "notes": [
            "样本 = dt_confirm 已确认且 horizon 已走完的 B1/B2/B3 买点",
            "「每年」为 30 只样本的中位数，非全市场分布",
            "min_samples=20 是当前展示门槛（insight.MIN_CONDITION_SAMPLES）",
        ],
    }


def to_markdown(rep: dict) -> str:
    lines = [
        "# 样本充足性预算（单股口径）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 样本：{rep['scope']['symbols']} 只，{rep['scope']['start']} ~ {rep['scope']['end']}",
        f"- 参数：`{rep['scope']['params_hash']}`，b1_mode=`{rep['scope']['b1_mode']}`",
        "",
        "| 周期 | 单股中位样本 | 每年信号数 | 到 20 个需 | 到 30 个需 | 到 50 个需 | 已达标(≥20) 只数 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for horizon in sorted(rep["per_year"], key=int):
        item = rep["per_year"][horizon]
        years = item["years_needed"]
        lines.append(
            f"| {horizon} 日 | {item['median_signals']:.0f} | {item['median_per_year']} | "
            f"{years['20']} 年 | {years['30']} 年 | {years['50']} 年 | {item['symbols_ge_20']} |"
        )
    lines += ["", "口径说明："] + [f"- {n}" for n in rep["notes"]] + [""]
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"sample_budget_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"sample_budget_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
