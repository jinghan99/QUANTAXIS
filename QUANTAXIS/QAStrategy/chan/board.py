"""M5：全市场信号榜的池化概率核心（纯计算）。

为什么池化
----------
单股条件样本太少：实测 20 只里 19 只在 horizon=5 退化为 ``base_rate``，
直接按单股概率排序等于按“个股历史漂移”排序。这里按
``(信号类型, 走势阶段, 0 轴位置, 中枢回拉)`` 分桶，用全市场样本估计
条件上涨概率，并给出样本量、Wilson 区间与相对基准的 ``edge``。
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence

__all__ = [
    "bucket_key", "pooled_probability", "resolve_probability",
    "score_candidate", "score_candidate_eb", "classify_board", "assign_boards",
    "assign_boards_v2",
    "BASE_KEY", "DEFAULT_BUY_MIN", "DEFAULT_WATCH_MIN", "DEFAULT_KAPPA",
]

BASE_KEY = "base_rate"
MIN_SAMPLES_DEFAULT = 20

#: 榜单分档阈值（买入档必须严格高于观察档）
DEFAULT_BUY_MIN = 65.0
DEFAULT_WATCH_MIN = 50.0
#: 信号类型的基础分（0~15）
SIGNAL_TYPE_SCORE = {"B1": 15.0, "B2": 12.0, "B3": 8.0}
#: 经验贝叶斯收缩强度（Wave 5；越大越向基准概率收缩）
DEFAULT_KAPPA = 30.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def score_candidate(item: dict) -> dict:
    """把候选信号打成 0~100 分（四项可解释的加权和）。

    | 组成 | 权重 | 口径 |
    | --- | ---: | --- |
    | 概率优势 | 50 | ``edge``（相对基准）从 -20pp~+30pp 线性映射 |
    | 样本充分度 | 20 | ``min(sample/100, 1) × 20`` |
    | 信号类型 | 15 | B1=15 / B2=12 / B3=8（依据历史胜率排序） |
    | 结构证据 | 15 | 中枢已回拉 0 轴 +7、0 轴下方 +8 |

    缺失字段按 0 计，不补默认值掩盖缺口；返回分项便于前端解释。
    """
    edge = item.get("edge")
    prob = _clamp(((float(edge) if edge is not None else 0.0) + 0.20) / 0.50, 0.0, 1.0) * 50
    sample = min(float(item.get("sample_size") or 0) / 100.0, 1.0) * 20
    type_score = SIGNAL_TYPE_SCORE.get(str(item.get("signal_type") or ""), 0.0)
    struct = (7.0 if item.get("touched") is True else 0.0) + (
        8.0 if item.get("below_zero") is True else 0.0
    )
    total = round(prob + sample + type_score + struct, 2)
    return {
        "score": total,
        "parts": {
            "probability": round(prob, 2),
            "sample": round(sample, 2),
            "signal_type": round(type_score, 2),
            "structure": round(struct, 2),
        },
    }


def _sigmoid(value: float) -> float:
    if value >= 30:
        return 1.0
    if value <= -30:
        return 0.0
    return 1.0 / (1.0 + math.exp(-value))


def score_candidate_eb(item: dict, kappa: float = DEFAULT_KAPPA) -> dict:
    """Wave 5：经验贝叶斯收缩 + 信息比率评分。

    ``p_post = (wins + kappa*p_base) / (n + kappa)``（Beta 先验），
    ``se = sqrt(p_post(1-p_post)/(n+kappa))``，``z = (p_post - p_base)/se``；
    分数为 ``100 * sigmoid(z)``（z=0 → 50，单调、可跨日比较）。

    不参与结构加分（``below_zero`` / ``touched`` 已由预登记判为 blocked）。
    缺 ``sample_size`` / ``up_probability`` / ``base_rate`` 时返回
    ``status="unavailable"``，不补默认值。
    """
    n = int(item.get("sample_size") or 0)
    up = item.get("up_probability")
    base = item.get("base_rate")
    if base is None:
        base = (item.get("base") or {}).get("up_probability") if isinstance(
            item.get("base"), dict
        ) else None
    if n <= 0 or up is None or base is None:
        return {
            "score": None,
            "status": "unavailable",
            "reason": "缺少 sample_size/up_probability/base_rate",
            "parts": {"sample": n, "up_probability": up, "base_rate": base},
        }
    base = min(max(float(base), 1e-6), 1 - 1e-6)
    wins = float(up) * n
    alpha = max(kappa, 1e-6) * base
    beta_ = max(kappa, 1e-6) * (1 - base)
    p_post = (wins + alpha) / (n + alpha + beta_)
    se = math.sqrt(max(p_post * (1 - p_post) / (n + max(kappa, 1e-6)), 1e-12))
    z = (p_post - base) / se
    return {
        "score": round(100.0 * _sigmoid(z), 2),
        "status": "available",
        "parts": {
            "p_post": round(p_post, 6),
            "p_base": round(base, 6),
            "kappa": kappa,
            "sample": n,
            "information_ratio": round(z, 4),
        },
    }


def classify_board(score: float, buy_min: float = DEFAULT_BUY_MIN,
                   watch_min: float = DEFAULT_WATCH_MIN) -> str:
    """``buy`` / ``watch`` / ``reject``；要求 ``buy_min > watch_min``。"""
    if buy_min <= watch_min:
        raise ValueError("buy_min 必须严格大于 watch_min")
    if score >= buy_min:
        return "buy"
    if score >= watch_min:
        return "watch"
    return "reject"


def _wilson(successes: int, total: int, z: float = 1.96) -> List[float]:
    if total <= 0:
        return [0.0, 1.0]
    ratio = successes / total
    denom = 1 + z * z / total
    centre = (ratio + z * z / (2 * total)) / denom
    margin = z * math.sqrt(ratio * (1 - ratio) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def bucket_key(record: dict) -> Dict[str, str]:
    """桶键：类型 / 阶段 / 0 轴 / 回拉；缺失值记为 ``unknown``，不猜默认值。"""
    def _text(value) -> str:
        if value is None:
            return "unknown"
        return str(value)

    return {
        "signal_type": _text(record.get("signal_type")),
        "stage": _text(record.get("stage")),
        "below_zero": _text(record.get("below_zero")),
        "touched": _text(record.get("touched")),
    }


def _stats(returns: Sequence[float]) -> dict:
    usable = [r for r in returns if r is not None]
    if not usable:
        return {"status": "insufficient_samples", "sample_size": 0}
    ups = sum(1 for r in usable if r > 0)
    downs = sum(1 for r in usable if r < 0)
    flats = len(usable) - ups - downs
    return {
        "status": "available",
        "sample_size": len(usable),
        "up_probability": round(ups / len(usable), 6),
        "down_probability": round(downs / len(usable), 6),
        "flat_probability": round(flats / len(usable), 6),
        "up_interval_95": _wilson(ups, len(usable)),
        "mean_return": round(sum(usable) / len(usable), 6),
    }


def pooled_probability(
    records: Iterable[dict],
    min_samples: int = MIN_SAMPLES_DEFAULT,
) -> dict:
    """按四级桶 → 类型+方向 → 全样本基准逐级降级。

    ``records`` 每项需含 ``return``（未来 N 日收益）与可选的分桶字段。
    返回 ``{"base": ..., "buckets": {...}, "method": ...}``；
    样本不足的桶显式标 ``insufficient_samples``，不用默认值填充。
    """
    items = list(records)
    base = _stats([item.get("return") for item in items])
    buckets: Dict[str, dict] = {}
    grouped: Dict[str, List[float]] = {}
    for item in items:
        key = bucket_key(item)
        label = "|".join(key.values())
        grouped.setdefault(label, []).append(item.get("return"))
    for label, returns in grouped.items():
        stats = _stats(returns)
        stats["key"] = label
        stats["basis"] = "full_bucket" if stats.get("sample_size", 0) >= min_samples else "insufficient_samples"
        buckets[label] = stats

    type_groups: Dict[str, List[float]] = {}
    for item in items:
        type_groups.setdefault(str(item.get("signal_type") or "unknown"), []).append(
            item.get("return")
        )
    by_type = {}
    for label, returns in type_groups.items():
        stats = _stats(returns)
        stats["basis"] = "signal_type" if stats.get("sample_size", 0) >= min_samples else "insufficient_samples"
        by_type[label] = stats

    return {
        "method": "pooled_conditional_frequency",
        "validation_status": "in_sample_descriptive_not_oos",
        "min_samples": min_samples,
        "base": base,
        "buckets": buckets,
        "by_type": by_type,
        "notes": [
            "条件概率为全市场样本内历史频率，未做样本外校准，不构成收益承诺",
            "桶样本不足时按 类型 → 全样本基准 降级，并显式标注 basis",
        ],
    }


def resolve_probability(
    record: dict,
    pooled: dict,
    min_samples: Optional[int] = None,
) -> dict:
    """给单条记录取概率：桶 → 类型 → 基准，并计算 ``edge``。"""
    key = bucket_key(record)
    label = "|".join(key.values())
    threshold = pooled.get("min_samples", MIN_SAMPLES_DEFAULT) if min_samples is None else min_samples
    bucket = pooled.get("buckets", {}).get(label)
    if bucket and bucket.get("sample_size", 0) >= threshold:
        chosen, basis = bucket, "full_bucket"
    else:
        type_stats = pooled.get("by_type", {}).get(str(record.get("signal_type") or "unknown"))
        if type_stats and type_stats.get("sample_size", 0) >= threshold:
            chosen, basis = type_stats, "signal_type"
        else:
            chosen, basis = pooled.get("base", {}), BASE_KEY
    base_up = (pooled.get("base") or {}).get("up_probability")
    up = chosen.get("up_probability")
    return {
        "basis": basis,
        "status": chosen.get("status", "insufficient_samples"),
        "sample_size": chosen.get("sample_size", 0),
        "up_probability": up,
        "down_probability": chosen.get("down_probability"),
        "flat_probability": chosen.get("flat_probability"),
        "up_interval_95": chosen.get("up_interval_95"),
        "mean_return": chosen.get("mean_return"),
        "base_rate": base_up,
        "edge": round(up - base_up, 6) if (up is not None and base_up is not None) else None,
    }


#: 分位分档参数
BUY_QUANTILE = 0.10          # 买入榜：前 10%
WATCH_QUANTILE = 0.30        # 观察榜：前 30%（含买入）
ABSOLUTE_FLOOR = 55.0        # 绝对下限（弱市兜底）
MIN_BUY_SAMPLE = 20          # 买入榜要求的最小池化样本
MIN_POOL_FOR_QUANTILE = 20   # 候选少于该数量时退化为固定阈值


def assign_boards(
    scored: Sequence[dict],
    *,
    buy_quantile: float = BUY_QUANTILE,
    watch_quantile: float = WATCH_QUANTILE,
    absolute_floor: float = ABSOLUTE_FLOOR,
    min_buy_sample: int = MIN_BUY_SAMPLE,
    min_pool: int = MIN_POOL_FOR_QUANTILE,
    buy_min: float = DEFAULT_BUY_MIN,
    watch_min: float = DEFAULT_WATCH_MIN,
    max_buy: int = 0,
) -> dict:
    """当日动态分档：前 ``buy_quantile`` 进买入榜、前 ``watch_quantile`` 进观察榜。

    规则（按分数降序）：
    - 买入榜：排名前 ``buy_quantile``，且 ``edge > 0``、``sample >= min_buy_sample``、``score >= absolute_floor``；
    - 观察榜：排名前 ``watch_quantile`` 且 ``edge > 0``（不满足买入条件的也进观察）；
    - 其余剔除。

    ``max_buy > 0`` 时买入榜名额不超过 ``max_buy``（Wave 5：可持仓数 ×2），
    超出部分降级到观察榜，避免强市出现几十只“买入”。
    池子少于 ``min_pool`` 时退化为固定阈值（``buy_min`` / ``watch_min``），并标注 basis。
    """
    if not (0 < watch_quantile <= 1 and 0 < buy_quantile < watch_quantile):
        raise ValueError("需满足 0 < buy_quantile < watch_quantile <= 1")
    items = sorted(scored, key=lambda r: (-float(r.get("score") or 0), r.get("security_id") or ""))
    total = len(items)
    result = {"items": [], "counts": {"buy": 0, "watch": 0, "reject": 0},
              "basis": "absolute", "cutoffs": {"buy_min": buy_min, "watch_min": watch_min}}

    if total < min_pool:
        for item in items:
            score = float(item.get("score") or 0)
            board = classify_board(score, buy_min, watch_min)
            entry = {**item, "board": board}
            result["counts"][board] += 1
            if board != "reject":
                result["items"].append(entry)
        return result

    buy_cut = max(1, int(round(total * buy_quantile)))
    if max_buy > 0:
        buy_cut = min(buy_cut, max_buy)
    watch_cut = max(buy_cut + 1, int(round(total * watch_quantile)))
    result["basis"] = "percentile"
    result["cutoffs"] = {
        "buy_rank": buy_cut,
        "max_buy": max_buy,
        "watch_rank": watch_cut,
        "buy_cutoff_score": float(items[buy_cut - 1].get("score") or 0),
        "watch_cutoff_score": float(items[min(watch_cut, total) - 1].get("score") or 0),
        "absolute_floor": absolute_floor,
    }
    for index, item in enumerate(items):
        score = float(item.get("score") or 0)
        edge = item.get("edge")
        sample = int(item.get("sample_size") or 0)
        positive = edge is not None and float(edge) > 0
        if index < buy_cut and positive and sample >= min_buy_sample and score >= absolute_floor:
            board = "buy"
        elif index < watch_cut and positive:
            board = "watch"
        else:
            board = "reject"
        result["counts"][board] += 1
        if board != "reject":
            result["items"].append({**item, "board": board})
    return result


#: V2 评分榜单阈值（与《评分系统 V2.0》的等级一致：A 及以上进买入榜，B/C 进观察榜）
V2_BUY_SCORE = 75.0
V2_WATCH_SCORE = 50.0


def assign_boards_v2(
    scored: Sequence[dict],
    *,
    buy_score: float = V2_BUY_SCORE,
    watch_score: float = V2_WATCH_SCORE,
    max_buy: int = 20,
    fallback_top: int = 5,
) -> dict:
    """V2 榜单：按质量分数降序，同分按 60 日动量降序、再按代码。

    - 结构硬性过滤未通过 → 直接 reject（即使分数很高）；
    - ``score >= buy_score``（默认 75 = A）→ 买入榜，最多 ``max_buy`` 个；
    - ``score >= watch_score``（默认 50 = C）→ 观察榜；
    - 其余 reject；
    - **兜底**：当日没有任何 C 级以上候选时，按分数展示前 ``fallback_top`` 个为观察，
      并在 ``fallback_used`` 标记（前端据此提示“今日无优质信号”，不冒充 A/B 级）。
    """
    if watch_score >= buy_score:
        raise ValueError("watch_score 必须小于 buy_score")

    # 同分时：先按模型优先级（B2/B3 优先、T4 次之、B1 最后），再按 60 日动量
    MODEL_PRIORITY = {"B2": 0, "B3": 0, "T4": 1, "B1": 2}

    def sort_key(item: dict):
        score = float(item.get("score") or 0.0)
        ret60 = item.get("ret60")
        momentum = float(ret60) if ret60 is not None else -9.99
        priority = MODEL_PRIORITY.get(str(item.get("model") or ""), 3)
        return (-score, priority, -momentum, item.get("security_id") or "")

    ordered = sorted(scored, key=sort_key)
    passed_items = [
        item for item in ordered
        if bool((item.get("hard_filter") or {}).get("passed", True))
    ]
    qualifies = [
        item for item in passed_items
        if float(item.get("score") or 0.0) >= watch_score
    ]
    fallback_used = not qualifies and fallback_top > 0 and bool(passed_items)
    fallback_ids = {
        id(item) for item in passed_items[:fallback_top]
    } if fallback_used else set()

    counts = {"buy": 0, "watch": 0, "reject": 0}
    items = []
    for item in ordered:
        hard = item.get("hard_filter") or {}
        passed = bool(hard.get("passed", True))
        score = float(item.get("score") or 0.0)
        if not passed:
            board = "reject"
        elif fallback_used:
            board = "watch" if id(item) in fallback_ids else "reject"
        elif score >= buy_score and counts["buy"] < max_buy:
            board = "buy"
        elif score >= watch_score:
            board = "watch"
        else:
            board = "reject"
        counts[board] += 1
        if board != "reject":
            items.append({**item, "board": board})
    return {
        "items": items,
        "counts": counts,
        "basis": "score_v2",
        "fallback_used": fallback_used,
        "cutoffs": {
            "buy_score": buy_score,
            "watch_score": watch_score,
            "max_buy": max_buy,
            "fallback_top": fallback_top,
            "grade_bands": "S+>=90, S>=85, A>=75, B>=65, C>=50, D<50",
        },
    }
