"""试验登记表（Wave 4.3）：每个被评估过的配置都必须留痕。

为什么需要
----------
同一数据集上反复尝试配置会抬高「最佳格子」的显著性。这里把**每一次**
评估得到的假设与 p 值写进 ``trials.jsonl``，报告据此做 Holm-Bonferroni
校正，避免只展示赢家。

用法
----
```bash
python doc/chan/cases/trials.py list            # 查看已登记
python doc/chan/cases/trials.py holm            # 对全部 p 值做 Holm 校正
```
"""
from __future__ import annotations

import json
import pathlib
import sys
import types
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules.setdefault(_name, _pkg)

DEFAULT_PATH = pathlib.Path(__file__).resolve().parent / "trials.jsonl"


def append_trial(
    hypothesis: str,
    p_value: float,
    *,
    source: str,
    metric: str,
    value,
    params_hash: str = "",
    universe: str = "",
    note: str = "",
    path: pathlib.Path | str = DEFAULT_PATH,
) -> dict:
    """追加一条试验记录（JSON Lines），返回写下的记录。"""
    record = {
        "logged_at": datetime.now().isoformat(timespec="seconds"),
        "hypothesis": hypothesis,
        "p_value": round(float(p_value), 6),
        "metric": metric,
        "value": value,
        "source": source,
        "params_hash": params_hash,
        "universe": universe,
        "note": note,
    }
    target = pathlib.Path(path)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load(path: pathlib.Path | str = DEFAULT_PATH) -> list[dict]:
    target = pathlib.Path(path)
    if not target.exists():
        return []
    rows = []
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def holm(rows: list[dict]) -> list[dict]:
    from QUANTAXIS.QAStrategy.chan.metrics import holm_bonferroni

    if not rows:
        return []
    adjusted = holm_bonferroni([row["p_value"] for row in rows])
    out = []
    for row, adj in zip(rows, adjusted):
        out.append({**row, "p_holm": round(adj, 6), "significant_5pct": adj < 0.05})
    return out


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "list"
    rows = load()
    if action == "list":
        if not rows:
            print("（空）尚未登记任何试验")
            return 0
        for row in rows:
            print(f"{row['logged_at']}  {row['hypothesis']}  p={row['p_value']}  {row['metric']}={row['value']}")
        return 0
    if action == "holm":
        for row in holm(rows):
            flag = "显著" if row["significant_5pct"] else "不显著"
            print(f"{row['hypothesis']}: p={row['p_value']} → p_holm={row['p_holm']}（{flag}）")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
