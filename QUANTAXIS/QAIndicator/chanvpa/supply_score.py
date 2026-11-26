"""Supply Exhaustion（100）：下跌量能、波幅、推进效率、支撑测试。"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

import numpy as np

from .legs import LegUnavailable, build_leg_profile
from .score_math import make_part, module_result

__all__ = ["score_supply"]


def _legs(chan_result: Any, features: Any, index_by_date: dict[date, int]):
    down = [bi for bi in getattr(chan_result, "bis", []) if getattr(bi, "direction", 0) < 0]
    if len(down) < 2:
        return None, None
    try:
        last = build_leg_profile(down[-1], features, index_by_date)
        prev = build_leg_profile(down[-2], features, index_by_date)
    except LegUnavailable:
        return None, None
    return last, prev


def _support_test(features: Any, params: Any) -> tuple[Optional[float], dict[str, Any]]:
    lookback = int(params.support_lookback_bars)
    window = features.tail(lookback)
    if len(window) < 20:
        return None, {"reason": "support_window_too_short"}
    lows = window["low"].to_numpy(dtype=float)
    closes = window["close"].to_numpy(dtype=float)
    candidates = [
        index for index in range(2, len(lows) - 2)
        if lows[index] <= lows[index - 1] and lows[index] <= lows[index - 2]
        and lows[index] <= lows[index + 1] and lows[index] <= lows[index + 2]
    ]
    if len(candidates) < 2:
        return None, {"reason": "support_touches_insufficient", "touches": len(candidates)}
    atr = window["atr"].dropna()
    atr_value = float(atr.iloc[-1]) if len(atr) else float(np.median(lows) * 0.02)
    tolerance = max(atr_value * 0.5, 1e-9)
    last, prev = candidates[-1], candidates[-2]
    same_zone = abs(lows[last] - lows[prev]) <= tolerance
    hold = lows[last] >= lows[prev] - tolerance * 0.2
    recovery = closes[-1] > closes[last]
    ratio = 0.0
    if same_zone:
        ratio += 0.4
    if hold:
        ratio += 0.3
    if recovery:
        ratio += 0.3
    return ratio, {"touches": len(candidates), "same_zone": bool(same_zone),
                   "hold": bool(hold), "recovery": bool(recovery),
                   "atr": round(atr_value, 6)}


def _efficiency(profile: Any) -> Optional[float]:
    if profile.volume_mean is None or profile.atr_mean is None:
        return None
    denominator = profile.volume_mean * profile.atr_mean
    if denominator <= 0:
        return None
    return abs(profile.price_change) / denominator


def score_supply(chan_result: Any, features: Any, params: Any) -> dict[str, Any]:
    index_by_date = {day: index for index, day in enumerate(features["date"])}
    last, prev = _legs(chan_result, features, index_by_date)
    parts: dict[str, Any] = {}

    if last is None or prev is None:
        for name, maximum in (("volume_decay", params.supply_volume),
                              ("range_contraction", params.supply_range),
                              ("efficiency_decay", params.supply_efficiency)):
            parts[name] = make_part(0, maximum, "missing", {"reason": "comparable_down_legs_missing"})
    else:
        length_ratio = last.bar_count / max(prev.bar_count, 1)
        comparable = (params.leg_length_ratio <= length_ratio
                      <= 1 / params.leg_length_ratio)
        # 日均量与 ATR 归一化效率本身已消除长度影响；长度差异只做轻度惩罚。
        length_penalty = 1.0 if comparable else 0.85
        volume_ratio = (last.volume_mean / prev.volume_mean
                        if last.volume_mean and prev.volume_mean else None)
        new_low = last.low < prev.low
        if volume_ratio is None:
            parts["volume_decay"] = make_part(0, params.supply_volume, "missing")
        else:
            if volume_ratio <= 0.6:
                ratio = 1.0
            elif volume_ratio <= 0.8:
                ratio = 0.75
            elif volume_ratio <= 1.0:
                ratio = 0.4
            else:
                ratio = 0.1
            if new_low and ratio > 0.5:
                ratio = 0.5
            ratio *= length_penalty
            parts["volume_decay"] = make_part(
                params.supply_volume * ratio, params.supply_volume,
                evidence={"ratio": round(volume_ratio, 4), "new_low": bool(new_low),
                          "length_ratio": round(length_ratio, 3),
                          "length_penalty": length_penalty})

        last_eff, prev_eff = _efficiency(last), _efficiency(prev)
        if last_eff is None or prev_eff is None or prev_eff <= 0:
            parts["efficiency_decay"] = make_part(0, params.supply_efficiency, "missing")
        else:
            efficiency_ratio = last_eff / prev_eff
            if efficiency_ratio <= 0.6:
                ratio = 1.0
            elif efficiency_ratio <= 0.8:
                ratio = 0.75
            elif efficiency_ratio <= 1.0:
                ratio = 0.45
            else:
                ratio = 0.15
            ratio *= length_penalty
            parts["efficiency_decay"] = make_part(
                params.supply_efficiency * ratio, params.supply_efficiency,
                evidence={"ratio": round(efficiency_ratio, 4),
                          "length_ratio": round(length_ratio, 3)})

        shrink = last.body_shrink_ratio
        if shrink is None:
            parts["range_contraction"] = make_part(0, params.supply_range, "missing")
        else:
            if shrink <= 0.7:
                ratio = 1.0
            elif shrink <= 0.9:
                ratio = 0.65
            elif shrink <= 1.1:
                ratio = 0.35
            else:
                ratio = 0.05
            parts["range_contraction"] = make_part(
                params.supply_range * ratio, params.supply_range,
                evidence={"body_shrink_ratio": round(shrink, 4)})

    support_ratio, support_evidence = _support_test(features, params)
    if support_ratio is None:
        parts["support_test"] = make_part(0, params.supply_support, "missing", support_evidence)
    else:
        parts["support_test"] = make_part(
            params.supply_support * support_ratio, params.supply_support,
            evidence=support_evidence)

    result = module_result(parts, params.minimum_completeness)
    result["legs"] = None if last is None else {
        "last_bars": last.bar_count, "prev_bars": prev.bar_count,
        "last_low": last.low, "prev_low": prev.low,
    }
    return result
