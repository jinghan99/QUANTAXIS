"""Wave 1：PIT 等价性审计（只读）。

问题
----
回测消费的是「窗口末端结构」的信号集；而实盘在任意 as_of 只能看到
「截至当日重算」的信号集。两者不一致 → 回测等于事后筛选。

方法
----
对每个标的、每个 as_of 时点：
- A：全序列分析，取 `dt_confirm <= as_of` 的信号；
- B：物理截断 `bars[:as_of+1]` 后重新分析的全部信号；
比较 `(type, dt, dt_confirm)` 集合差。

输出
----
``door/chan/cases/pit_audit_YYYYMMDD.{json,md}``：差异率、按类型分布、样本明细。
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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import trading_params  # noqa: E402

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2021-01-01"
STEP = 20          # 每隔多少根 bar 取一个 as_of
MIN_HISTORY = 250


def key(signal) -> tuple:
    return (
        signal.type,
        signal.dt.date().isoformat(),
        signal.dt_confirm.date().isoformat(),
    )


def audit_symbol(bars, params) -> dict:
    full = analyze(list(bars), params, symbol=bars[0].symbol, freq="D")
    diffs: list[dict] = []
    checked = 0
    base_count = 0
    for index in range(MIN_HISTORY, len(bars), STEP):
        as_of = bars[index].dt.date().isoformat()
        left = {
            key(s) for s in full.signals
            if s.dt_confirm is not None and s.dt_confirm.date().isoformat() <= as_of
        }
        snap = analyze(list(bars[: index + 1]), params, symbol=bars[0].symbol, freq="D")
        right = {key(s) for s in snap.signals if s.dt_confirm is not None}
        lost = left - right
        gained = right - left
        checked += 1
        base_count += len(left)
        if lost or gained:
            diffs.append({
                "as_of": as_of,
                "lost": sorted(lost)[:5],
                "gained": sorted(gained)[:5],
                "lost_count": len(lost),
                "gained_count": len(gained),
            })
    return {
        "symbol": bars[0].symbol,
        "checked_points": checked,
        "signal_instances": base_count,
        "diff_points": len(diffs),
        "diff_rate": round(len(diffs) / checked, 4) if checked else None,
        "samples": diffs[:10],
    }


def main() -> dict:
    loader = DailyBarLoader()
    params = trading_params()
    reports = []
    for code in SYMBOLS:
        bars = loader.load(code, START, "2026-11-14", market=market_of(code))
        if len(bars) < MIN_HISTORY + STEP:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        reports.append(audit_symbol(bars, params))
    loader.close()

    total_points = sum(r["checked_points"] for r in reports)
    diff_points = sum(r["diff_points"] for r in reports)
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"start": START, "end": "2026-11-14", "symbols": len(reports),
                  "step": STEP, "min_history": MIN_HISTORY},
        "summary": {
            "checked_points": total_points,
            "diff_points": diff_points,
            "clean": diff_points == 0,
        },
        "symbols": reports,
    }


def to_markdown(rep: dict) -> str:
    s = rep["summary"]
    lines = [
        "# Wave 1 · PIT 等价性审计",
        "",
        f"- 生成：{rep['generated']}",
        f"- 样本：{rep['scope']['symbols']} 只，步长 {rep['scope']['step']} 根，"
        f"{rep['scope']['start']} ~ {rep['scope']['end']}",
        f"- 检查点：{s['checked_points']}，出现差异：{s['diff_points']} → "
        f"**{'通过（无差异）' if s['clean'] else '存在结构存续偏差'}**",
        "",
        "| 标的 | 检查点 | 信号实例 | 差异点 | 差异率 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for item in sorted(rep["symbols"], key=lambda r: -r["diff_points"])[:15]:
        lines.append(
            f"| {item['symbol']} | {item['checked_points']} | {item['signal_instances']} | "
            f"{item['diff_points']} | {item['diff_rate']:.2%} |"
        )
    worst = [r for r in rep["symbols"] if r["samples"]]
    if worst:
        lines += ["", "## 差异示例", ""]
        for item in worst[:3]:
            sample = item["samples"][0]
            lines.append(
                f"- {item['symbol']} @ {sample['as_of']}：丢失 {sample['lost_count']}、"
                f"新增 {sample['gained_count']}，例：{sample['lost'][:2]}"
            )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"pit_audit_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"pit_audit_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
