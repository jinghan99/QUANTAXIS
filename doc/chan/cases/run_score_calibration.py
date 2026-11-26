"""Wave 5.2：评分校准报告（样本内训练 → 样本外检验）。

做法
----
1. 用 ``2020-01-02 ~ 2024-12-31`` 的已确认买点作为**训练集**，构建池化概率表；
2. 用 ``2025-01-01`` 起的买点作为**检验集**（不参与任何拟合）；
3. 比较三种预测器的 Brier 分数：
   - 基准：训练集无条件上涨频率；
   - 池化：桶 → 类型 → 基准降级后的条件频率；
   - 经验贝叶斯：``(wins + kappa*p_base)/(n + kappa)``，``kappa=30``；
4. 按经验贝叶斯分数分十档，检查实际上涨率与平均收益是否单调。

只读，输出 ``doc/chan/cases/score_calibration_YYYYMMDD.{json,md}``。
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

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_c3_debias import LISTED_SAMPLE, MIN_BARS, START  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.board import (  # noqa: E402
    pooled_probability,
    resolve_probability,
    score_candidate_eb,
)
from QUANTAXIS.QAStrategy.chan.profiles import trading_params  # noqa: E402

BUY_TYPES = ("B1", "B2", "B3")
HORIZONS = (1, 5, 20)
TRAIN_END = "2024-12-31"
TEST_START = "2025-01-01"


def build_records(bars, horizon: int, params, symbol: str) -> list[dict]:
    result = analyze(bars, params)
    index = {b.dt.date(): i for i, b in enumerate(bars)}
    out = []
    for signal in result.signals:
        if signal.type not in BUY_TYPES or signal.dt_confirm is None:
            continue
        idx = index.get(signal.dt_confirm.date())
        if idx is None or idx + horizon >= len(bars):
            continue
        obs = signal.evidence.get("obs") or {}
        out.append({
            "security_id": symbol,
            "signal_type": signal.type,
            "confirm_on": signal.dt_confirm.date().isoformat(),
            "stage": (obs.get("trend_stage") or {}).get("stage"),
            "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
            "touched": (obs.get("pullback_zero") or {}).get("touched"),
            "return": bars[idx + horizon].close / bars[idx].close - 1,
        })
    return out


def brier(pairs) -> float | None:
    usable = [(p, y) for p, y in pairs if p is not None]
    if not usable:
        return None
    return round(sum((p - y) ** 2 for p, y in usable) / len(usable), 6)


def deciles(rows: list[dict]) -> list[dict]:
    ordered = sorted(rows, key=lambda r: r["score"], reverse=True)
    if len(ordered) < 20:
        return []
    size = max(1, len(ordered) // 10)
    out = []
    for i in range(10):
        chunk = ordered[i * size:(i + 1) * size] if i < 9 else ordered[i * size:]
        if not chunk:
            continue
        ups = sum(1 for r in chunk if r["return"] > 0)
        out.append({
            "decile": i + 1,
            "count": len(chunk),
            "up_rate": round(ups / len(chunk), 4),
            "mean_return": round(sum(r["return"] for r in chunk) / len(chunk), 6),
            "score_range": [round(min(r["score"] for r in chunk), 2),
                            round(max(r["score"] for r in chunk), 2)],
        })
    return out


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    pairs = [(market_of(c), c) for c in LISTED_SAMPLE]
    batch = loader.load_batch(pairs, START, end)
    loader.close()

    params = trading_params()
    reports = {}
    for horizon in HORIZONS:
        records = []
        for market, code in pairs:
            bars = batch.get(f"{market}{code}")
            if not bars or len(bars) < MIN_BARS:
                continue
            for i, bar in enumerate(bars):
                bar.idx = i
            records.extend(build_records(bars, horizon, params, f"{market}{code}"))
        train = [r for r in records if r["confirm_on"] <= TRAIN_END]
        test = [r for r in records if r["confirm_on"] >= TEST_START]
        pooled = pooled_probability(train)
        base_rate = (pooled.get("base") or {}).get("up_probability")

        rows = []
        for record in test:
            prob = resolve_probability(record, pooled)
            eb = score_candidate_eb({
                "sample_size": prob["sample_size"],
                "up_probability": prob["up_probability"],
                "base_rate": prob["base_rate"],
            })
            rows.append({
                "return": record["return"],
                "basis": prob["basis"],
                "p_base": base_rate,
                "p_pooled": prob["up_probability"],
                "p_eb": (eb.get("parts") or {}).get("p_post"),
                "score": eb.get("score"),
            })

        usable = [r for r in rows if r["p_eb"] is not None]
        b_base = brier([(r["p_base"], 1.0 if r["return"] > 0 else 0.0) for r in rows])
        b_pooled = brier([(r["p_pooled"], 1.0 if r["return"] > 0 else 0.0) for r in rows])
        b_eb = brier([(r["p_eb"], 1.0 if r["return"] > 0 else 0.0) for r in usable])
        buckets = deciles(usable)
        violations = sum(
            1 for a, b in zip(buckets, buckets[1:]) if b["up_rate"] < a["up_rate"]
        )
        basis_counts = {}
        for r in rows:
            basis_counts[r["basis"]] = basis_counts.get(r["basis"], 0) + 1
        reports[str(horizon)] = {
            "train_records": len(train),
            "test_records": len(test),
            "usable_test_records": len(usable),
            "base_rate": base_rate,
            "brier": {"base": b_base, "pooled": b_pooled, "eb": b_eb},
            "brier_skill_vs_base": {
                "pooled": round(1 - b_pooled / b_base, 4) if b_base and b_pooled else None,
                "eb": round(1 - b_eb / b_base, 4) if b_base and b_eb else None,
            },
            "basis_counts": basis_counts,
            "deciles": buckets,
            "monotone_violations": violations,
            "verdict": {
                "eb_beats_base": bool(b_base and b_eb and b_eb < b_base),
                "pooled_beats_base": bool(b_base and b_pooled and b_pooled < b_base),
                "decile_monotone": violations <= 1,
            },
        }

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {
            "start": START,
            "end": end,
            "train_end": TRAIN_END,
            "test_start": TEST_START,
            "symbols": len(pairs),
            "params_hash": params.params_hash(),
            "b1_mode": params.b1_mode,
            "kappa": 30.0,
        },
        "horizons": reports,
        "notes": [
            "训练/检验按 dt_confirm 切分，检验集不参与概率表拟合",
            "股票池仅当前 30 只，含幸存者偏差；结论不能外推全市场",
            "kappa=30 为冻结值，未在检验集上搜索",
        ],
    }


def to_markdown(rep: dict) -> str:
    scope = rep["scope"]
    lines = [
        "# Wave 5.2 · 评分校准（样本外 Brier / 分位单调性）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 训练 ≤ {scope['train_end']}；检验 ≥ {scope['test_start']}；"
        f"{scope['symbols']} 只；参数 `{scope['params_hash']}`；kappa={scope['kappa']}",
        "",
        "| 周期 | 训练样本 | 检验样本 | 基准率 | Brier(基准) | Brier(池化) | Brier(EB) | 技巧(池化) | 技巧(EB) | 单调档位 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for horizon in sorted(rep["horizons"], key=int):
        item = rep["horizons"][horizon]
        b, skill = item["brier"], item["brier_skill_vs_base"]
        lines.append(
            f"| {horizon} 日 | {item['train_records']} | {item['test_records']} | "
            f"{item['base_rate'] or 0:.2%} | {b['base']} | {b['pooled']} | {b['eb']} | "
            f"{skill['pooled']} | {skill['eb']} | "
            f"{'✅' if item['verdict']['decile_monotone'] else '❌'}（{item['monotone_violations']}） |"
        )
    lines += ["", "## 十分位（按 EB 分数降序）", ""]
    for horizon in sorted(rep["horizons"], key=int):
        item = rep["horizons"][horizon]
        if not item["deciles"]:
            continue
        lines += [f"### {horizon} 日", "",
                  "| 档 | 样本 | 分数区间 | 实际上涨率 | 平均收益 |",
                  "| ---: | ---: | --- | ---: | ---: |"]
        for row in item["deciles"]:
            lines.append(
                f"| {row['decile']} | {row['count']} | "
                f"{row['score_range'][0]}~{row['score_range'][1]} | "
                f"{row['up_rate']:.2%} | {row['mean_return']:+.2%} |"
            )
        lines.append("")
    lines += ["口径说明："] + [f"- {n}" for n in rep["notes"]] + [""]
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"score_calibration_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"score_calibration_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
