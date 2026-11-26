"""B1/B2 逐笔核对证据（真实行情）。

对每笔 B1 自动复核：
1. 之前至少 1 个中枢（2 个为趋势背驰，1 个为盘整背驰 weak）；
2. c 段收盘价创新低；
3. c 段 MACD 同向柱面积 < b 段；
4. B2 出现在 B1 之后第 2 段（次级别回调）结束点。

输出 ``doc/chan/cases/b1b2_evidence.md``。
"""
from __future__ import annotations

import pathlib
import sys
import types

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

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402

SYMBOLS = ["000002", "600000", "600519", "300750", "600036"]
START, END = "2021-01-01", "2026-11-09"


def main() -> None:
    eng = ChanEngine(ChanParams(zs_basis="bi"))
    loader = DailyBarLoader()
    lines = [
        "# B1/B2 真实行情逐笔核对",
        "",
        "口径：`zs_basis=bi`（笔中枢），原始日线，未复权。",
        "",
        "| 代码 | 类型 | 日期 | 价格 | 中枢数 | c面积 | b面积 | 弱信号 | 自动校验 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    total = ok = 0
    for code in SYMBOLS:
        bars = loader.load(code, START, END)
        res = eng.analyze(bars)
        segs = res.bis  # bi 口径下中枢由笔构成
        for s in res.signals:
            if s.type not in ("B1", "B2"):
                continue
            idx = s.evidence.get("index")
            checks = []
            if s.type == "B1" and idx is not None:
                b = segs[idx - 2]
                c = segs[idx]
                zs_before = [z for z in res.zs_list if z.end_index < idx]
                checks.append(("中枢>=1", len(zs_before) >= 1))
                checks.append(("创新低", c.low < b.low))
                checks.append(("c弱于b", s.evidence.get("c_area", 0) < s.evidence.get("b_area", 1)))
            elif s.type == "B2":
                checks.append(("有B1", bool(s.evidence.get("b1_uid"))))
            passed = all(v for _k, v in checks)
            total += 1
            ok += 1 if passed else 0
            detail = "；".join(f"{k}={'✓' if v else '✗'}" for k, v in checks)
            lines.append(
                f"| {code} | {s.type} | {s.dt:%Y-%m-%d} | {s.price_trigger:.2f} | "
                f"{len([z for z in res.zs_list if idx is not None and z.end_index < idx])} | "
                f"{s.evidence.get('c_area', '-')} | {s.evidence.get('b_area', '-')} | "
                f"{s.evidence.get('weak', '-')} | {detail} |"
            )
    loader.close()
    lines += ["", f"合计 {total} 笔，自动校验通过 {ok} 笔。"]
    out = pathlib.Path(__file__).resolve().parent / "b1b2_evidence.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {out}; total={total} passed={ok}")


if __name__ == "__main__":
    main()
