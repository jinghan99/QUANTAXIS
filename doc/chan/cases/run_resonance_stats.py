"""多周期共振统计（D 定方向 + 60m 定买点）。

统计 2026-09 起 60min 数据上的共振信号数量、拒绝原因与 5 日前瞻收益。

只读数据库；输出 ``resonance_YYYYMMDD.json/.md``。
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
    ("QUANTAXIS.QAData", "QUANTAXIS/QAData"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules[_name] = _pkg

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_universe_validation import START, select_universe  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.resonance import resonance_signals, summarize  # noqa: E402

MIN_START, END = "2026-09-01", "2026-11-10"
FWD = 5


def forward_return(daily_bars, when: datetime, days: int = FWD):
    """信号日之后第 1 个交易日开盘买入，持有 ``days`` 个交易日收盘卖出。"""
    idx = None
    for i, b in enumerate(daily_bars):
        if b.dt > when:
            idx = i
            break
    if idx is None or idx + days >= len(daily_bars):
        return None
    return daily_bars[idx + days].close / daily_bars[idx].open - 1


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    params = ChanParams(zs_basis="bi")
    eng = ChanEngine(params)

    accepted_rets, rejected_rets = [], []
    by_trend = {}
    rows = []
    totals = {"fine_buy_signals": 0, "accepted": 0, "rejected_down": 0,
              "with_fwd": 0, "symbols": 0}

    for sym in symbols:
        try:
            daily = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(daily) < 1200:
            continue
        try:
            min_bars = loader.load_min(sym[-6:], MIN_START, END)
        except Exception:  # noqa: BLE001
            continue
        totals["symbols"] += 1

        coarse = eng.analyze(daily)
        fine = eng.analyze(min_bars)
        fine_buys = [s for s in fine.signals if s.direction > 0]
        totals["fine_buy_signals"] += len(fine_buys)

        res = resonance_signals(fine, coarse)
        accepted = {r.fine_uid for r in res if r.direction > 0}
        uid_trend = {r.fine_uid: r.coarse_trend for r in res if r.direction > 0}
        totals["accepted"] += len(accepted)

        for s in fine_buys:
            when = s.dt_confirm or s.dt
            ret = forward_return(daily, when)
            if ret is None:
                continue
            totals["with_fwd"] += 1
            if s.uid in accepted:
                accepted_rets.append(ret)
                by_trend.setdefault(uid_trend.get(s.uid, "未知"), []).append(ret)
            else:
                rejected_rets.append(ret)

        for r in res[:5]:
            rows.append(r.to_dict())

    def stat(v):
        if not v:
            return {}
        return {
            "n": len(v),
            "mean": round(statistics.mean(v), 6),
            "median": round(statistics.median(v), 6),
            "win_rate": round(sum(1 for x in v if x > 0) / len(v), 4),
        }

    report = {
        "generated": date.today().isoformat(),
        "level_pair": ["D", "60m"],
        "data": {"min_range": [MIN_START, END]},
        "totals": totals,
        "accepted_perf": stat(accepted_rets),
        "rejected_perf": stat(rejected_rets),
        "by_coarse_trend": {k: stat(v) for k, v in by_trend.items()},
        "samples": rows[:15],
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"resonance_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 多周期共振统计（D → 60m）",
        "",
        f"- 生成：{report['generated']}",
        f"- 60min 区间：{MIN_START} ~ {END}",
        f"- 标的数：{totals['symbols']}",
        f"- 60m 买入信号：{totals['fine_buy_signals']}，共振通过：{totals['accepted']}",
        f"- 有 5 日前瞻收益的样本：{totals['with_fwd']}",
        "",
        "| 分组 | 样本 | 平均 5 日收益 | 中位 | 胜率 |",
        "|---|---|---|---|---|",
    ]
    for name, st in (("共振通过", report["accepted_perf"]), ("被拒绝", report["rejected_perf"])):
        if st:
            lines.append(f"| {name} | {st['n']} | {st['mean']} | {st['median']} | {st['win_rate']} |")
    lines += ["", "## 按大级别走势拆分", "", "| 大级别 | 样本 | 平均 | 中位 | 胜率 |", "|---|---|---|---|---|"]
    for k, st in report["by_coarse_trend"].items():
        if st:
            lines.append(f"| {k} | {st['n']} | {st['mean']} | {st['median']} | {st['win_rate']} |")
    lines += ["", "> 前瞻收益：信号后首个交易日开盘买入，持有 5 个交易日收盘卖出，未计费用。"]
    (HERE / f"resonance_{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"totals": totals, "accepted": report["accepted_perf"],
                      "rejected": report["rejected_perf"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
