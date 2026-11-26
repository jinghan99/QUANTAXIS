"""区间套替代定义的一次性对照统计。

对每个上级别 B1/S1 的 ``c`` 段窗口，比较四种“下级确认”定义：

| 定义 | 含义 |
|---|---|
| A 严格 | 下级出现**同类型**买卖点（B1→B1） |
| B 宽松 | 下级出现**同方向任一**买卖点（B1→B1/B2/B3） |
| C 中枢 | 下级窗口内存在 ≥1 个中枢 |
| D 趋势 | 下级窗口内存在 ≥2 个中枢 |

级别对：周线→日线、日线→60m。

只读数据库；输出 ``nesting_alt_YYYYMMDD.json/.md``。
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
from QUANTAXIS.QAData.chan.resample import resample_weekly  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402

END = "2026-11-09"
MIN_START = "2026-09-01"
BUY = ("B1", "B2", "B3")
SELL = ("S1", "S2", "S3")


def _p(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


def evaluate(sig, bars, eng, min_bars=20):
    ev = sig.evidence or {}
    sdt, edt = _p(sig.evidence["c_sdt"]), _p(sig.evidence["c_edt"])
    win = [b for b in bars if sdt <= b.dt <= edt]
    if len(win) < min_bars:
        return {"A": False, "B": False, "C": False, "D": False, "bars": len(win)}
    for i, b in enumerate(win):
        b.idx = i
    res = eng.analyze(win)
    wanted = BUY if sig.direction > 0 else SELL
    return {
        "A": any(x.type == sig.type for x in res.signals),
        "B": any(x.type in wanted for x in res.signals),
        "C": len(res.zs_list) >= 1,
        "D": len(res.zs_list) >= 2,
        "bars": len(win),
    }


def run_pair(name, cross, fine, eng, min_bars=20, eligible_from=None):
    totals = {"signals": 0, "eligible": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    for sig in cross.signals:
        if sig.type not in ("B1", "S1"):
            continue
        totals["signals"] += 1
        if eligible_from is not None:
            if not sig.evidence.get("c_edt"):
                continue
            if _p(sig.evidence["c_edt"]) < eligible_from:
                continue
        totals["eligible"] += 1
        r = evaluate(sig, fine, eng, min_bars)
        for k in ("A", "B", "C", "D"):
            totals[k] += 1 if r[k] else 0
    rate = lambda k: round(totals[k] / totals["eligible"], 4) if totals["eligible"] else 0.0
    return {
        "pair": name,
        "signals": totals["signals"],
        "eligible": totals["eligible"],
        "A_strict": rate("A"),
        "B_any_same_dir": rate("B"),
        "C_has_zs": rate("C"),
        "D_has_2zs": rate("D"),
    }


def main() -> None:
    symbols = select_universe(240)
    loader = DailyBarLoader()
    params = ChanParams(zs_basis="bi")
    eng = ChanEngine(params)

    wd = []
    d60 = []
    for sym in symbols:
        try:
            daily = loader.load(sym[-6:], START, END)
        except Exception:  # noqa: BLE001
            continue
        if len(daily) < 1200:
            continue
        weekly = resample_weekly(daily)
        if len(weekly) >= 60:
            wres = eng.analyze(weekly)
            wd.append(run_pair("W→D", wres, daily, eng, min_bars=20))
        try:
            min_bars = loader.load_min(sym[-6:], MIN_START, END)
        except Exception:  # noqa: BLE001
            continue
        dres = eng.analyze(daily)
        d60.append(run_pair("D→60m", dres, min_bars, eng, min_bars=20,
                            eligible_from=datetime(2026, 9, 1)))
    loader.close()

    def merge(rows):
        if not rows:
            return {}
        out = {"pair": rows[0]["pair"], "symbols": len(rows)}
        for k in ("signals", "eligible", "A_strict", "B_any_same_dir", "C_has_zs", "D_has_2zs"):
            out[k] = round(sum(r[k] for r in rows) / len(rows), 4)
        return out

    report = {
        "generated": date.today().isoformat(),
        "note": "每标的先算比率再平均；eligible 为可检验信号数（取均值）",
        "pairs": [merge(wd), merge(d60)],
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"nesting_alt_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 区间套替代定义对照",
        "",
        f"- 生成：{report['generated']}",
        f"- {report['note']}",
        "",
        "| 级别对 | 标的 | 可检验信号/标的 | A 严格 | B 同方向任一 | C 有≥1中枢 | D 有≥2中枢 |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in report["pairs"]:
        if not p:
            continue
        lines.append(
            f"| {p['pair']} | {p['symbols']} | {p['eligible']:.1f} | "
            f"{p['A_strict']:.2%} | {p['B_any_same_dir']:.2%} | {p['C_has_zs']:.2%} | {p['D_has_2zs']:.2%} |"
        )
    (HERE / f"nesting_alt_{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
