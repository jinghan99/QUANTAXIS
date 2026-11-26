"""D→60m 区间套统计（使用 2026-09 起的 60min 数据）。

只读数据库；输出 ``nesting_d60_YYYYMMDD.json/.md``。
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
from QUANTAXIS.QAIndicator.chan.levels import finer_level  # noqa: E402
from QUANTAXIS.QAIndicator.chan.nesting import nested_confirm  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402

MIN_START, END = "2026-09-01", "2026-11-10"


def _p(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    params = ChanParams(zs_basis="bi")
    eng = ChanEngine(params)

    total = 0
    eligible = 0
    confirmed = 0
    rows = []
    no_min_data = 0

    for sym in symbols:
        try:
            bars = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(bars) < 1200:
            continue
        res = eng.analyze(bars)
        cand = [s for s in res.signals if s.type in ("B1", "S1")]
        if not cand:
            continue
        try:
            min_bars = loader.load_min(sym[-6:], MIN_START, END)
        except Exception:  # noqa: BLE001
            no_min_data += 1
            continue
        total += len(cand)
        for sig in cand:
            ev = sig.evidence or {}
            if not ev.get("c_edt") or _p(ev["c_edt"]) < datetime(2026, 9, 1):
                continue
            eligible += 1
            nr = nested_confirm(sig, [(finer_level("D"), min_bars)], params=params, min_bars=20)
            confirmed += 1 if nr.confirmed else 0
            rows.append(
                {
                    "symbol": sym,
                    "type": sig.type,
                    "dt": sig.dt.date().isoformat(),
                    "confirmed": nr.confirmed,
                    "confidence": nr.confidence,
                    "note": nr.notes[0] if nr.notes else "",
                }
            )
    loader.close()

    report = {
        "generated": date.today().isoformat(),
        "level_pair": ["D", finer_level("D")],
        "data": {"min_range": [MIN_START, END], "source": "quantaxis.stock_min"},
        "daily_signals": total,
        "eligible": eligible,
        "confirmed": confirmed,
        "confirm_rate": round(confirmed / eligible, 4) if eligible else 0.0,
        "symbols_without_min_data": no_min_data,
        "samples": rows[:15],
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"nesting_d60_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# D→60m 区间套统计",
        "",
        f"- 生成：{report['generated']}",
        f"- 60min 数据区间：{MIN_START} ~ {END}",
        f"- 日线 B1/S1 总数：{total}",
        f"- 可检验（c 段结束于 2026-09 之后）：{eligible}",
        f"- 60m 确认：{confirmed}（{report['confirm_rate']:.2%}）",
        f"- 无 60min 数据的标的：{no_min_data}",
        "",
        "| 标的 | 类型 | 日期 | 确认 | 置信度 | 说明 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows[:20]:
        lines.append(
            f"| {r['symbol']} | {r['type']} | {r['dt']} | {r['confirmed']} | "
            f"{r['confidence']} | {r['note'] or '-'} |"
        )
    (HERE / f"nesting_d60_{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("daily_signals", "eligible", "confirmed", "confirm_rate",
                       "symbols_without_min_data")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
