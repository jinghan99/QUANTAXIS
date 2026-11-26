"""把本批报告里的假设登记进 ``trials.jsonl``（Wave 4.3，幂等）。

读取（只读）：
- ``portfolio_stats_*.json``：每个配置的「超额均值 > 0」p 值；
- ``confirmation_*.json``：封存窗口的 p 值；
- ``score_calibration_*.json``：各周期的 Brier 技巧（作为描述性指标，p 记为缺失时不登记）。

同一 ``hypothesis`` + ``source`` 已存在则跳过，重复运行不会产生重复行。
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from trials import append_trial, load  # noqa: E402


def _iter(paths):
    for path in sorted(paths):
        yield path, json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    existing = {(row["hypothesis"], row["source"]) for row in load()}
    added = 0

    for path, rep in _iter(HERE.glob("portfolio_stats_*.json")):
        source = path.stem
        for name, item in (rep.get("reports") or {}).items():
            boot = item.get("excess_bootstrap") or {}
            p = boot.get("p_one_sided")
            if p is None:
                continue
            hypothesis = f"portfolio_daily_excess>0:{name}"
            if (hypothesis, source) in existing:
                continue
            append_trial(
                hypothesis, p, source=source, metric="annualized_excess",
                value=(item.get("excess") or {}).get("annualized_excess"),
                params_hash=(rep.get("scope") or {}).get("params_hash", ""),
                universe=f"symbols={rep['scope']['symbols_analyzed']}",
                note="组合层日超额（同池等权基准），月份块 bootstrap 单侧 p",
            )
            added += 1

    for path, rep in _iter(HERE.glob("confirmation_*.json")):
        source = path.stem
        boot = (rep.get("sealed") or {}).get("bootstrap") or {}
        p = boot.get("p_one_sided")
        if p is None:
            continue
        hypothesis = "sealed_window_excess>0"
        if (hypothesis, source) in existing:
            continue
        append_trial(
            hypothesis, p, source=source, metric="annualized_excess",
            value=(rep.get("sealed") or {}).get("annualized_excess"),
            params_hash=rep.get("params_hash", ""),
            universe=f"symbols={rep['scope']['symbols_analyzed']}",
            note=f"预登记封存窗口，spec={rep.get('spec_hash')}，结论 {rep.get('verdict')}",
        )
        added += 1

    print(f"新增 {added} 条试验记录；当前共 {len(load())} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
