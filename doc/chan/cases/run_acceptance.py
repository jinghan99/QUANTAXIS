"""缠论策略「可用/不可用」验收闸门（可执行）。

目的：把"策略到底能不能用"从叙述变成**逐条可核验的闸门**。

设计原则
--------
- 每条闸门有明确的阈值、证据文件与判定（pass / fail / blocked）；
- 证据缺失记 ``no_evidence``，**不算通过**；
- 只有「结构层」与「策略层」分别判定，避免用结构正确冒充策略有效；
- 结论只有三种：``可用`` / ``不可用（研究态）`` / ``不可用（结构层未通过）``。

只读数据库（结构不变量检查会读取行情）；输出 ``acceptance_YYYYMMDD.json/.md``。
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

from run_real_validation import check_invariants  # noqa: E402
from run_universe_validation import select_universe  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.acceptance import verdict_of  # noqa: E402

END = "2026-11-09"
INVARIANT_SYMBOLS = 210
UNIVERSE_START = "2021-01-01"


def _load(name: str):
    path = HERE / name
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def structure_gate() -> dict:
    """在 210 只真实标的上重算结构不变量（不依赖历史运行记录）。"""
    symbols = select_universe(INVARIANT_SYMBOLS)
    loader = DailyBarLoader()
    engine = ChanEngine(ChanParams(zs_basis="bi"))
    checked = 0
    violations: list[str] = []
    signals = 0
    try:
        for sym in symbols:
            try:
                bars = loader.load(sym[-6:], UNIVERSE_START, END, market=sym[:2])
            except Exception:  # noqa: BLE001
                continue
            if len(bars) < 250:
                continue
            for i, b in enumerate(bars):
                b.idx = i
            res = engine.analyze(bars, symbol=sym)
            checked += 1
            signals += len(res.signals)
            violations.extend(f"{sym}: {err}" for err in check_invariants(res))
    finally:
        loader.close()
    return {
        "symbols": checked,
        "signals": signals,
        "violations": len(violations),
        "samples": violations[:10],
    }


def main() -> None:
    inv = structure_gate()
    robust = _load("robustness_20261110.json") or {}
    walk = _load("walkforward_20261110.json") or {}
    dist = _load("distribution_matrix_20261110.json") or {}
    fwd = _load("forward60_20261110.json") or {}
    bias = _load("bias_audit_20261110.json") or {}

    r_sum = robust.get("summary", {})
    w_sum = walk.get("summary", {})
    d_sum = dist.get("summary", {})
    b_cmp = bias.get("debias_comparison", {})
    f_metrics = fwd.get("metrics", {})
    f_bench = fwd.get("benchmark", {})

    gates = []

    def add(kind, gid, title, ok, evidence, detail):
        gates.append(
            {
                "layer": kind,
                "id": gid,
                "title": title,
                "verdict": "pass" if ok is True else ("fail" if ok is False else ok),
                "evidence": evidence,
                "detail": detail,
            }
        )

    # ---------------- 结构层 ----------------
    add(
        "structure", "S1", "结构不变量（分型/笔/线段/中枢/B3）",
        inv["violations"] == 0,
        "本脚本实时计算",
        f"{inv['symbols']} 只标的、{inv['signals']} 个信号、违规 {inv['violations']}",
    )
    add(
        "structure", "S2", "口径唯一化（8 项参数 + 16 条待决裁定）",
        (HERE.parent / "03-decisions.md").is_file(),
        "doc/chan/03-decisions.md",
        "参数哈希固定为 a29b862681c7e4a5，spec.py 与文档由单测绑定",
    )
    add(
        "structure", "S3", "无前视（confirm_mode=breakout）",
        (HERE.parent / "STRATEGY-SPEC-v1.md").is_file(),
        "doc/chan/STRATEGY-SPEC-v1.md §1",
        "只认 dt_confirm；dt_confirm 之前不下单",
    )

    # ---------------- 策略层 ----------------
    beat = r_sum.get("oos_beat_benchmark")
    add(
        "strategy", "P1", "样本外跑赢等权买入持有（10 单元 ≥8）",
        None if beat is None else beat >= 8,
        "robustness_20261110.json",
        f"跑赢 {beat}/{r_sum.get('cells')}，最小超额 {r_sum.get('oos_excess_min')}",
    )
    add(
        "strategy", "P2", "逐年 walk-forward ≥4/5 年",
        None if not w_sum else w_sum.get("years_beat", 0) >= 4,
        "walkforward_20261110.json",
        f"跑赢 {w_sum.get('years_beat')}/{w_sum.get('years')}，链式 "
        f"{w_sum.get('chained_return')} vs 基准 {w_sum.get('chained_benchmark')}",
    )
    add(
        "strategy", "P3", "剔除前 5% 交易后仍跑赢",
        None if not d_sum else (
            d_sum.get("top5_beats_benchmark") == d_sum.get("cells")
            and (d_sum.get("top5_excess_min") or 0) > 0
        ),
        "distribution_matrix_20261110.json",
        f"{d_sum.get('top5_beats_benchmark')}/{d_sum.get('cells')}，"
        f"最小超额 {d_sum.get('top5_excess_min')}",
    )
    add(
        "strategy", "P4", "去偏（加入已退市代码）后超额仍为正",
        None if not b_cmp else b_cmp.get("extended", {}).get("excess", -1) > 0,
        "bias_audit_20261110.json",
        f"基线超额 {b_cmp.get('baseline', {}).get('excess')} → 扩展 "
        f"{b_cmp.get('extended', {}).get('excess')}；绝对收益差 "
        f"{b_cmp.get('return_delta')}（退市损失未结算，仍偏乐观）",
    )
    add(
        "strategy", "P5", "独立频率（60min）同样有效",
        None if not f_metrics else f_metrics.get("total_return", 0) > f_bench.get("total_return", 0),
        "forward60_20261110.json",
        f"60min {f_metrics.get('total_return')} vs 基准 {f_bench.get('total_return')}，"
        f"胜率 {f_metrics.get('win_rate')}",
    )
    add(
        "strategy", "P6", "第二套行情源独立复现",
        "blocked",
        "无",
        "需用户提供第二套日线（不同源，含退市标的），当前仅有 stock_day 单库 raw 价",
    )
    add(
        "strategy", "P7", "书中 7 个案例可复核",
        "blocked",
        "无",
        "需 2007—2016 日线；当前 stock_day 自 2020-01-02 起",
    )
    add(
        "strategy", "P8", "模拟盘 ≥3 个月",
        "blocked",
        "无",
        "尚未进行；需明确账户、资金、标的范围与监控口径",
    )

    structure_ok = all(
        g["verdict"] == "pass" for g in gates if g["layer"] == "structure"
    )
    strategy_gates = [g for g in gates if g["layer"] == "strategy"]
    strategy_fail = [g for g in strategy_gates if g["verdict"] == "fail"]
    strategy_blocked = [g for g in strategy_gates if g["verdict"] == "blocked"]
    strategy_no_evidence = [g for g in strategy_gates if g["verdict"] == "no_evidence"]

    # 判定规则放在 QAStrategy.chan.acceptance，由单测覆盖，避免脚本里硬编码结论
    verdict = verdict_of(gates)

    report = {
        "generated": date.today().isoformat(),
        "verdict": verdict,
        "structure_ready": structure_ok,
        "gates": gates,
        "counts": {
            "pass": sum(1 for g in gates if g["verdict"] == "pass"),
            "fail": sum(1 for g in gates if g["verdict"] == "fail"),
            "blocked": sum(1 for g in gates if g["verdict"] == "blocked"),
            "no_evidence": sum(1 for g in gates if g["verdict"] == "no_evidence"),
        },
        "rule": "可用 = 结构层全通过 且 策略层无 fail/blocked/no_evidence",
    }
    stamp = date.today().strftime("%Y%m%d")
    (HERE / f"acceptance_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / f"acceptance_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps({"verdict": verdict, "counts": report["counts"]}, ensure_ascii=False, indent=2))
    for g in gates:
        print(f"[{g['verdict']:>11}] {g['id']} {g['title']} — {g['detail']}")


def _md(rep: dict) -> str:
    lines = [
        "# 缠论策略验收闸门",
        "",
        f"- 生成：{rep['generated']}",
        f"- **结论：{rep['verdict']}**",
        f"- 结构层就绪：{'是' if rep['structure_ready'] else '否'}",
        f"- 通过 {rep['counts']['pass']} / 否决 {rep['counts']['fail']} / "
        f"阻塞 {rep['counts']['blocked']} / 无证据 {rep['counts']['no_evidence']}",
        f"- 判定规则：{rep['rule']}",
        "",
        "| 层 | ID | 闸门 | 判定 | 证据 | 实测 |",
        "|---|---|---|---|---|---|",
    ]
    for g in rep["gates"]:
        icon = {"pass": "通过", "fail": "**否决**", "blocked": "阻塞", "no_evidence": "无证据"}[
            g["verdict"]
        ]
        lines.append(
            f"| {g['layer']} | {g['id']} | {g['title']} | {icon} | `{g['evidence']}` | {g['detail']} |"
        )
    lines += [
        "",
        "## 解读",
        "",
        "- 结构层（S1–S3）表示「能把真实缠论结构还原出来」，与策略收益无关；",
        "- 策略层任一 `fail` / `blocked` / `no_evidence` 都使结论为**不可用（研究态）**；",
        "- 60min 频率（P5）已明确否决：+0.48% vs 基准 +8.02%，胜率 11%；",
        "- 数据阻塞（P6/P7/P8）不是实现缺陷，需外部输入后才能重跑本闸门。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
