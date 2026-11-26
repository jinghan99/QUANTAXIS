"""B2 评分模型（100 分制，纯计算）。

口径依据：``doc/chanvpa/00-roadmap.md`` 第 6.2 节与
``doc/chanvpa/01-spec-v1.md``。

原则
----
- 结构成立优先于分数：结构不成立时 ``hard_gate.passed=False``，分数只作诊断；
- 缺失分项记 ``missing``，不加分、不补默认值；``completeness < 0.70`` 时不给等级；
- 只使用 ``as_of`` 及以前已完成的 bar；结构确认只认 ``dt_confirm``；
- 单根放量、单根长下影、单日缩量都不足以单独产生可执行信号。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional, Protocol

import numpy as np
import pandas as pd

from .context import TrendContext
from .legs import LegProfile

__all__ = [
    "ABSORPTION_KINDS",
    "B2Inputs",
    "DEMAND_KINDS",
    "SUPPLY_KINDS",
    "VpaObservation",
    "bar_demand",
    "bar_supply",
    "build_b2_signal",
    "score_b2",
]

#: 需求侧事件（VPA 现有事件名，不新增别名）。
DEMAND_KINDS = frozenset({
    "upward_price_volume_confirmation",
    "hammer",
    "buying_climax_sequence",
    "downtrend_climax_candidate",
    "stopping_volume_bullish_candidate",
})
#: 供应侧事件。
SUPPLY_KINDS = frozenset({
    "downward_price_volume_confirmation",
    "shooting_star",
    "selling_climax_sequence",
    "uptrend_climax_candidate",
    "stopping_volume_bearish_candidate",
    "distribution_warning",
})
#: 低位承接（VPA 的 absorption 语义）。
ABSORPTION_KINDS = frozenset({"absorption_strength"})

_INACTIVE_STATUSES = frozenset({"failed", "expired"})
_TREND_WINDOW = 5


class ScoringParameters(Protocol):
    volume_high_ratio: float
    volume_low_ratio: float
    demand_volume_ratio: float
    close_high_location: float
    close_low_location: float
    body_directional_fraction: float
    body_small_fraction: float
    pullback_volume_strong: float
    pullback_volume_mild: float
    pullback_volume_neutral: float
    retrace_shallow: float
    retrace_normal: float
    retrace_deep: float
    down_decay_threshold: float
    body_shrink_threshold: float
    minimum_rr: float
    score_s: float
    score_a: float
    score_b: float
    score_c: float
    minimum_completeness: float


@dataclass(frozen=True)
class VpaObservation:
    """评分层需要的最小 VPA 事件视图（不依赖策略层的事件类）。"""

    kind: str
    direction: str
    index: int
    observed_on: date
    status: str
    confirmed_on: Optional[date] = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class B2Inputs:
    """一次 B2 评分所需的全部已计算输入（不取数、不再做结构计算）。"""

    signal: Any
    parent: Any | None
    as_of: date
    features: pd.DataFrame
    confirm_index: int
    up_leg: Optional[LegProfile]
    pullback_leg: Optional[LegProfile]
    prior_pullback_leg: Optional[LegProfile]
    up_leg_count: int
    observations: tuple[VpaObservation, ...]
    trend: TrendContext
    #: 前期上涨段（自底分型/B1 低点到回调前高点）的区间，用于回撤与目标价。
    advance_low: Optional[float] = None
    advance_high: Optional[float] = None


# ---------------------------------------------------------------------------
# 单根量价判定（与 VPA 口径一致，不做第二套阈值）
# ---------------------------------------------------------------------------
def _value(row: pd.Series, key: str) -> Optional[float]:
    if key not in row.index:
        return None
    value = row[key]
    if value is None or not np.isfinite(float(value)):
        return None
    return float(value)


def bar_demand(features: pd.DataFrame, index: int, parameters: ScoringParameters) -> bool:
    """需求增强单根：放量 + 收盘近高 + 实体明确 + 收盘高于前收。"""
    if not 0 <= index < len(features):
        return False
    row = features.iloc[index]
    volume = _value(row, "relative_volume")
    location = _value(row, "close_location")
    body = _value(row, "body_fraction")
    previous = _value(row, "previous_close")
    close = _value(row, "close")
    if None in (volume, location, body, previous, close):
        return False
    return (
        volume >= parameters.demand_volume_ratio
        and location >= parameters.close_high_location
        and body >= parameters.body_directional_fraction
        and close > previous
    )


def bar_supply(features: pd.DataFrame, index: int, parameters: ScoringParameters) -> bool:
    """供应增强单根：放量 + 收盘近低 + 实体明确 + 收盘低于前收。"""
    if not 0 <= index < len(features):
        return False
    row = features.iloc[index]
    volume = _value(row, "relative_volume")
    location = _value(row, "close_location")
    body = _value(row, "body_fraction")
    previous = _value(row, "previous_close")
    close = _value(row, "close")
    if None in (volume, location, body, previous, close):
        return False
    return (
        volume >= parameters.demand_volume_ratio
        and location <= parameters.close_low_location
        and body >= parameters.body_directional_fraction
        and close < previous
    )


def _count_events(
    observations: Iterable[VpaObservation],
    kinds: frozenset[str],
    start: date,
    end: date,
) -> int:
    return sum(
        1
        for item in observations
        if item.kind in kinds
        and item.status not in _INACTIVE_STATUSES
        and start <= item.observed_on <= end
    )


# ---------------------------------------------------------------------------
# 分项
# ---------------------------------------------------------------------------
def _part(score: float, maximum: float, status: str = "available") -> dict[str, Any]:
    return {"score": round(float(score), 2), "max": float(maximum), "status": status}


def _structure(inputs: B2Inputs) -> dict[str, Any]:
    confirmed = (
        inputs.signal.dt_confirm is not None
        and inputs.signal.dt_confirm.date() <= inputs.as_of
    )
    score = 10.0 if confirmed else 0.0
    score += 4.0 if inputs.parent is not None else 0.0
    status = "available"
    hold = 0.0
    if inputs.pullback_leg is None:
        status = "missing"
    elif inputs.parent is not None:
        invalidate = float(getattr(inputs.parent, "price_invalidate", 0.0) or 0.0)
        if (invalidate > 0 and inputs.pullback_leg.low > invalidate
                and inputs.pullback_leg.bar_count >= 3):
            hold = 6.0
    return _part(score + hold, 20, status)


def _prior_advance(inputs: B2Inputs) -> dict[str, Any]:
    leg = inputs.up_leg
    if leg is None:
        return _part(0, 10, "missing")
    score = 4.0 if inputs.up_leg_count >= 2 else 0.0
    score += 3.0 if leg.return_pct >= 0.03 else 0.0
    supply = _count_events(inputs.observations, SUPPLY_KINDS, leg.start_date, leg.end_date)
    score += 3.0 if supply == 0 else 0.0
    return _part(score, 10)


def _contraction_ratio(inputs: B2Inputs) -> Optional[float]:
    if inputs.up_leg is None or inputs.pullback_leg is None:
        return None
    up_volume = inputs.up_leg.volume_mean
    pull_volume = inputs.pullback_leg.volume_mean
    if not up_volume or up_volume <= 0 or pull_volume is None:
        return None
    return pull_volume / up_volume


def _contraction(inputs: B2Inputs, parameters: ScoringParameters) -> tuple[dict[str, Any], Optional[float]]:
    ratio = _contraction_ratio(inputs)
    if ratio is None:
        return _part(0, 15, "missing"), None
    if ratio < parameters.pullback_volume_strong:
        score = 15.0
    elif ratio < parameters.pullback_volume_mild:
        score = 12.0
    elif ratio < parameters.pullback_volume_neutral:
        score = 7.0
    else:
        score = 0.0
    return _part(score, 15), ratio


def _retrace_ratio(inputs: B2Inputs) -> Optional[float]:
    """回调幅度以“前期上涨段”为基准，而不是最后一笔的小区间。

    只用最后一笔会在上涨笔很小时算出 >100% 的失真回撤；这里优先使用
    自 B1 低点到回调前高点的区间，缺失时才退回最后一笔。
    """
    if inputs.pullback_leg is None:
        return None
    low, high = inputs.advance_low, inputs.advance_high
    if low is None or high is None or high <= low:
        if inputs.up_leg is None:
            return None
        low, high = inputs.up_leg.low, inputs.up_leg.high
        if high <= low:
            return None
    return (high - inputs.pullback_leg.low) / (high - low)


def _depth(inputs: B2Inputs, parameters: ScoringParameters) -> tuple[dict[str, Any], Optional[float]]:
    ratio = _retrace_ratio(inputs)
    if ratio is None:
        return _part(0, 10, "missing"), None
    if ratio < parameters.retrace_shallow:
        score = 10.0
    elif ratio < parameters.retrace_normal:
        score = 8.0
    elif ratio < parameters.retrace_deep:
        score = 5.0
    else:
        score = 2.0
    return _part(score, 10), ratio


def _down_decay(inputs: B2Inputs) -> Optional[float]:
    """回调跌速 / 前一回调跌速；<1 表示下跌效率降低。"""
    current = inputs.pullback_leg
    previous = inputs.prior_pullback_leg
    if current is None or previous is None or current.bar_count <= 0 or previous.bar_count <= 0:
        return None
    current_speed = abs(current.price_change) / current.bar_count
    previous_speed = abs(previous.price_change) / previous.bar_count
    if previous_speed <= 0:
        return None
    return current_speed / previous_speed


def _supply_weakening(
    inputs: B2Inputs, parameters: ScoringParameters
) -> tuple[dict[str, Any], bool]:
    leg = inputs.pullback_leg
    if leg is None:
        return _part(0, 10, "missing"), False
    status = "available"
    supply = _count_events(inputs.observations, SUPPLY_KINDS, leg.start_date, leg.end_date)
    ratio = _contraction_ratio(inputs)
    decay = _down_decay(inputs)
    if leg.body_shrink_ratio is None or decay is None:
        status = "partial"

    body_shrinks = (
        leg.body_shrink_ratio is not None
        and leg.body_shrink_ratio <= parameters.body_shrink_threshold
    )
    no_supply = (
        ratio is not None
        and ratio < parameters.pullback_volume_mild
        and supply == 0
        and body_shrinks
        and decay is not None
        and decay < parameters.down_decay_threshold
    )
    score = 4.0 if no_supply else 0.0
    score += 3.0 if supply == 0 else 0.0
    score += 3.0 if body_shrinks else 0.0
    return _part(score, 10, status), no_supply


def _demand_return(
    inputs: B2Inputs, parameters: ScoringParameters
) -> tuple[dict[str, Any], bool]:
    index = inputs.confirm_index
    features = inputs.features
    if not 0 <= index < len(features):
        return _part(0, 20, "missing"), False
    row = features.iloc[index]
    close = _value(row, "close")
    location = _value(row, "close_location")
    volume = _value(row, "volume")
    relative = _value(row, "relative_volume")
    if close is None or location is None or volume is None or relative is None:
        return _part(0, 20, "missing"), False

    status = "available"
    confirm_day = features["date"].iloc[index]
    event_demand = _count_events(
        inputs.observations, DEMAND_KINDS, confirm_day, confirm_day) > 0
    demand = bar_demand(features, index, parameters) or event_demand
    score = 8.0 if demand else 0.0
    score += 4.0 if location >= parameters.close_high_location else 0.0

    prior = features.iloc[max(0, index - _TREND_WINDOW):index]
    if len(prior) < _TREND_WINDOW:
        status = "partial"
    else:
        prior_volume = [float(value) for value in prior["volume"] if np.isfinite(float(value))]
        prior_high = [float(value) for value in prior["high"] if np.isfinite(float(value))]
        if prior_volume and volume >= sum(prior_volume) / len(prior_volume):
            score += 4.0
        if prior_high and close > max(prior_high):
            score += 4.0
    return _part(score, 20, status), demand


def _higher_timeframe(inputs: B2Inputs) -> dict[str, Any]:
    trend = inputs.trend
    score = 2.0 if trend.ma20 is not None and trend.close > trend.ma20 else 0.0
    if trend.weekly_status != "available":
        return _part(score, 5, "missing")
    if trend.weekly_trend != "down":
        score += 3.0
    return _part(score, 5)


def _risk_reward(entry: float, inputs: B2Inputs) -> tuple[Optional[float], float, Optional[float]]:
    stop = float(getattr(inputs.signal, "price_invalidate", 0.0) or 0.0)
    target = None
    if inputs.advance_high is not None and inputs.advance_high > entry:
        target = inputs.advance_high
    if target is None and inputs.up_leg is not None and inputs.up_leg.high > entry:
        target = inputs.up_leg.high
    if target is None and inputs.trend.lookback_high is not None and inputs.trend.lookback_high > entry:
        target = inputs.trend.lookback_high
    if stop <= 0 or stop >= entry or target is None or target <= entry:
        return None, 0.0, target
    rr = (target - entry) / (entry - stop)
    table = ((3.0, 10.0), (2.5, 9.0), (2.0, 7.0), (1.5, 5.0), (1.0, 2.0))
    score = next((value for threshold, value in table if rr >= threshold), 0.0)
    return round(rr, 4), score, target


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def _grade(score: float, completeness: float, parameters: ScoringParameters) -> Optional[str]:
    if completeness < parameters.minimum_completeness:
        return None
    if score >= parameters.score_s:
        return "S"
    if score >= parameters.score_a:
        return "A"
    if score >= parameters.score_b:
        return "B"
    if score >= parameters.score_c:
        return "C"
    return "D"


def score_b2(inputs: B2Inputs, parameters: ScoringParameters) -> dict[str, Any]:
    """返回 B2 评分明细；不修改输入。"""
    if not 0 <= inputs.confirm_index < len(inputs.features):
        raise ValueError("confirm_index 超出特征序列范围")

    parts = {
        "chan_b2_structure": _structure(inputs),
        "prior_advance_quality": _prior_advance(inputs),
    }
    contraction, ratio = _contraction(inputs, parameters)
    parts["pullback_volume_contraction"] = contraction
    depth, retrace = _depth(inputs, parameters)
    parts["pullback_depth"] = depth
    weakening, no_supply = _supply_weakening(inputs, parameters)
    parts["pullback_supply_weakening"] = weakening
    demand_part, demand = _demand_return(inputs, parameters)
    parts["demand_return"] = demand_part
    parts["higher_timeframe"] = _higher_timeframe(inputs)

    entry = float(inputs.features["close"].iloc[inputs.confirm_index])
    rr, rr_score, target = _risk_reward(entry, inputs)
    parts["risk_reward"] = _part(rr_score, 10, "available" if rr is not None else "missing")

    total = round(sum(item["score"] for item in parts.values()), 2)
    total_max = sum(item["max"] for item in parts.values())
    available = sum(item["max"] for item in parts.values() if item["status"] == "available")
    completeness = round(available / total_max, 4) if total_max else 0.0
    grade = _grade(total, completeness, parameters)

    pullback_supply = (
        _count_events(inputs.observations, SUPPLY_KINDS,
                      inputs.pullback_leg.start_date, inputs.pullback_leg.end_date)
        if inputs.pullback_leg is not None else 0
    )
    reasons: list[str] = []
    if inputs.signal.dt_confirm is None:
        reasons.append("B2 结构尚未确认（缺少 dt_confirm）")
    if inputs.parent is None:
        reasons.append("前期一买缺失，二买无法成立")
    if inputs.pullback_leg is None:
        reasons.append("回调笔不可用")
    else:
        invalidate = float(getattr(inputs.parent, "price_invalidate", 0.0) or 0.0) \
            if inputs.parent is not None else 0.0
        if invalidate > 0 and inputs.pullback_leg.low <= invalidate:
            reasons.append(f"回调低点 {inputs.pullback_leg.low:.2f} 跌破一买失效价 {invalidate:.2f}")
    if ratio is not None and ratio >= parameters.pullback_volume_neutral:
        reasons.append(f"回调量比 {ratio:.2f} >= {parameters.pullback_volume_neutral}")
    if not demand:
        reasons.append("确认日未出现需求增强")
    if pullback_supply >= 2:
        reasons.append(f"回调期出现 {pullback_supply} 次供应增强")
    if rr is None:
        reasons.append("风险收益比不可计算（缺目标价或止损价）")
    elif rr < parameters.minimum_rr:
        reasons.append(f"风险收益比 {rr:.2f} < {parameters.minimum_rr}")
    if completeness < parameters.minimum_completeness:
        reasons.append(f"数据完整度 {completeness:.2f} < {parameters.minimum_completeness}")

    critical_missing = [
        name for name in ("chan_b2_structure", "pullback_volume_contraction",
                          "pullback_depth", "demand_return", "risk_reward")
        if parts[name]["status"] == "missing"
    ]
    gaps = [
        f"{name}:{parts[name]['status']}"
        for name in parts
        if parts[name]["status"] != "available"
    ]
    # D1：结构可算但存在量价/趋势缺口时输出 partial，且不可执行。
    status = "partial" if (gaps or critical_missing) else "completed"
    decay = _down_decay(inputs)
    return {
        "model": "B2",
        "score": total,
        "grade": grade,
        "completeness": completeness,
        "parts": parts,
        "risk_reward": rr,
        "hard_gate": {"passed": not reasons, "reasons": reasons},
        "status": status,
        "data_gaps": gaps,
        "evidence": {
            "pullback_volume_ratio": None if ratio is None else round(ratio, 4),
            "retrace_ratio": None if retrace is None else round(retrace, 4),
            "down_decay": None if decay is None else round(decay, 4),
            "no_supply": no_supply,
            "demand_bar": demand,
            "pullback_supply_events": pullback_supply,
            "entry_reference": round(entry, 4),
            "stop_price": round(float(getattr(inputs.signal, "price_invalidate", 0.0) or 0.0), 4),
            "target_price": None if target is None else round(float(target), 4),
        },
    }


def _group(parts: dict[str, dict[str, Any]], names: Iterable[str]) -> dict[str, Any]:
    selected = {name: parts[name] for name in names}
    return {
        "score": round(sum(item["score"] for item in selected.values()), 2),
        "max": sum(item["max"] for item in selected.values()),
        "parts": selected,
    }


def build_b2_signal(
    inputs: B2Inputs,
    parameters: ScoringParameters,
    *,
    security_id: str,
    name: Optional[str],
    security_payload: dict[str, Any],
) -> dict[str, Any]:
    """把 B2 评分装配成对外的 22 字段信号（不写库）。"""
    scored = score_b2(inputs, parameters)
    parts = scored["parts"]
    evidence = scored["evidence"]
    up_leg, pullback = inputs.up_leg, inputs.pullback_leg
    target = evidence["target_price"]

    valid_if = [
        "收盘价保持在二买回调低点之上",
        "需求增强后未出现连续放量下跌",
    ]
    invalid_if = [
        f"收盘价跌破结构止损 {evidence['stop_price']}",
        "回调阶段重新出现连续供应增强",
        "反弹缩量且未突破短期阻力",
    ]
    return {
        "security_id": security_id,
        "name": name,
        "as_of_date": inputs.as_of.isoformat(),
        "buy_type": "B2",
        "structure_state": {
            "signal_uid": getattr(inputs.signal, "uid", None),
            "confirmed": bool(inputs.signal.dt_confirm is not None),
            "confirmed_on": (
                inputs.signal.dt_confirm.date().isoformat()
                if inputs.signal.dt_confirm is not None else None
            ),
            "observed_on": inputs.signal.dt.date().isoformat(),
            "parent_b1": getattr(inputs.parent, "uid", None),
            "pullback_bars": pullback.bar_count if pullback else None,
        },
        "prior_advance_pct": None if up_leg is None else round(up_leg.return_pct, 6),
        "pullback_pct": evidence["retrace_ratio"],
        "pullback_volume_ratio": evidence["pullback_volume_ratio"],
        "vpa_state": {
            "demand": evidence["demand_bar"],
            "supply": evidence["pullback_supply_events"] > 0,
            "absorption": _count_events(
                inputs.observations, ABSORPTION_KINDS,
                pullback.start_date if pullback else inputs.as_of,
                pullback.end_date if pullback else inputs.as_of,
            ) > 0,
            "no_supply": evidence["no_supply"],
            "no_demand": bool(
                up_leg is not None
                and up_leg.relative_volume_median is not None
                and up_leg.relative_volume_median < parameters.volume_low_ratio
            ),
        },
        "score_parts": {
            "chan": _group(parts, ("chan_b2_structure", "prior_advance_quality")),
            "vpa": _group(parts, ("pullback_volume_contraction", "pullback_depth",
                                  "pullback_supply_weakening", "demand_return")),
            "trend": _group(parts, ("higher_timeframe",)),
            "risk": _group(parts, ("risk_reward",)),
        },
        "score_total": scored["score"],
        "grade": scored["grade"],
        "entry_reference": evidence["entry_reference"],
        "stop_price": evidence["stop_price"],
        "target_price": target,
        "rr": scored["risk_reward"],
        "valid_if": valid_if,
        "invalid_if": invalid_if,
        "executable": bool(
            scored["hard_gate"]["passed"]
            and scored["status"] == "completed"
            and scored["grade"] in ("S", "A")
        ),
        "status": scored["status"],
        "completeness": scored["completeness"],
        "data_gaps": scored["data_gaps"],
        "hard_gate": scored["hard_gate"],
        "meta": {
            **security_payload,
            "model": "B2",
            "score_parts_all": parts,
        },
    }
