"""区间套真实行情统计：周线买卖点 → 日线递归确认。

只读数据库；输出 ``nesting_YYYYMMDD.json/.md``。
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

from run_universe_validation import START, END, select_universe  # noqa: E402
from QUANTAXIS.QAData.chan.resample import resample_monthly, resample_weekly  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.nesting import nested_confirm  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    raw = {}
    for sym in symbols:
        try:
            bars = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(bars) >= 1200:
            raw[sym] = bars
    loader.close()

    params = ChanParams(zs_basis="bi")
    eng = ChanEngine(params)

    rows = []
    monthly_rows = []
    for sym, bars in raw.items():
        monthly = resample_monthly(bars)
        weekly = resample_weekly(bars)
        if len(monthly) >= 24:
            mres = eng.analyze(monthly)
            for sig in mres.signals:
                if sig.type not in ("B1", "S1"):
                    continue
                nr = nested_confirm(sig, [("W", weekly)], params=params, min_bars=20)
                monthly_rows.append(
                    {
                        "symbol": sym, "type": sig.type,
                        "dt": sig.dt.date().isoformat(),
                        "confirmed": nr.confirmed,
                        "confidence": nr.confidence,
                        "note": nr.notes[0] if nr.notes else "",
                    }
                )
        if len(weekly) < 60:
            continue
        wres = eng.analyze(weekly)
        for sig in wres.signals:
            if sig.type not in ("B1", "S1"):
                continue
            nr = nested_confirm(
                sig,
                [("D", bars)],
                params=params,
                min_bars=20,
            )
            loose = nested_confirm(
                sig,
                [("D", bars)],
                params=params,
                min_bars=20,
                match_types=("B1", "B2", "B3") if sig.type.startswith("B") else ("S1", "S2", "S3"),
            )
            rows.append(
                {
                    "symbol": sym,
                    "type": sig.type,
                    "dt": sig.dt.date().isoformat(),
                    "confirmed": nr.confirmed,
                    "confidence": nr.confidence,
                    "levels_checked": nr.levels_checked,
                    "levels_confirmed": nr.levels_confirmed,
                    "loose_confirmed": loose.confirmed,
                    "note": nr.notes[0] if nr.notes else "",
                }
            )

    total = len(rows)
    confirmed = sum(1 for r in rows if r["confirmed"])
    by_type = {}
    for t in ("B1", "S1"):
        sub = [r for r in rows if r["type"] == t]
        by_type[t] = {
            "total": len(sub),
            "confirmed": sum(1 for r in sub if r["confirmed"]),
            "rate": round(
                sum(1 for r in sub if r["confirmed"]) / len(sub), 4
            ) if sub else 0.0,
        }
    notes = {}
    for r in rows:
        if r["note"]:
            key = r["note"].split(":")[0] + ":" + r["note"].split(":")[-1].strip()[:20]
            notes[key] = notes.get(key, 0) + 1

    loose_confirmed = sum(1 for r in rows if r["loose_confirmed"])
    m_total = len(monthly_rows)
    m_conf = sum(1 for r in monthly_rows if r["confirmed"])
    report = {
        "generated": date.today().isoformat(),
        "monthly_to_weekly": {
            "signals": m_total,
            "confirmed": m_conf,
            "rate": round(m_conf / m_total, 4) if m_total else 0.0,
            "samples": monthly_rows[:10],
        },
        "loose_confirmed": loose_confirmed,
        "loose_rate": round(loose_confirmed / total, 4) if total else 0.0,
        "universe": {"loaded": len(raw), "requested": 240},
        "data": {"source": "quantaxis.stock_day", "adj": "raw", "range": [START, END]},
        "weekly_signals": total,
        "confirmed": confirmed,
        "confirm_rate": round(confirmed / total, 4) if total else 0.0,
        "by_type": by_type,
        "notes": notes,
        "samples": rows[:15],
    }

    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"nesting_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"nesting_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("weekly_signals", "confirmed", "confirm_rate", "by_type")},
                     ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 区间套（周线 → 日线）统计",
        "",
        f"- 生成：{rep['generated']}",
        f"- 股票池：{rep['universe']['loaded']} 只",
        f"- 数据：{rep['data']['source']}（{rep['data']['adj']}），"
        f"{rep['data']['range'][0]} ~ {rep['data']['range'][1]}",
        f"- 周线 B1/S1 信号：{rep['weekly_signals']}，日线严格确认（同类型）："
        f"{rep['confirmed']}（{rep['confirm_rate']:.2%}）",
        f"- 日线宽松确认（任意同类买卖点）：{rep['loose_confirmed']}"
        f"（{rep['loose_rate']:.2%}）",
        f"- 月线→周线：{rep['monthly_to_weekly']['signals']} 个信号，确认 "
        f"{rep['monthly_to_weekly']['confirmed']}"
        f"（{rep['monthly_to_weekly']['rate']:.2%}）",
        "",
        "| 类型 | 信号数 | 日线确认 | 确认率 |",
        "|---|---|---|---|",
    ]
    for t, v in rep["by_type"].items():
        lines.append(f"| {t} | {v['total']} | {v['confirmed']} | {v['rate']:.2%} |")
    lines += ["", "## 未确认原因", "", "| 原因 | 次数 |", "|---|---|"]
    for k, v in sorted(rep["notes"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 样例", "",
              "| 标的 | 类型 | 日期 | 确认 | 置信度 | 说明 |", "|---|---|---|---|---|---|"]
    for r in rep["samples"]:
        lines.append(
            f"| {r['symbol']} | {r['type']} | {r['dt']} | {r['confirmed']} | "
            f"{r['confidence']} | {r['note'] or '-'} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
