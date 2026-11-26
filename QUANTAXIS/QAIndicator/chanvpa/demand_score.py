"""Demand Entry（100）：上涨量能、价格表现、收盘强度、需求突破。"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

import numpy as np

from .legs import LegUnavailable, build_leg_profile
from .score_math import make_part, module_result

__all__ = ["score_demand"]


def _last_up_leg(chan_result: Any, features: Any, index_by_date: dict[date, int]):
    ups = [bi for bi in getattr(chan_result, "bis", []) if getattr(bi, "direction", 0) > 0]
    if not ups:
        return None
    try:
        return build_leg_profile(ups[-1], features, index_by_date)
    except LegUnavailable:
        return None


def score_demand(chan_result: Any, bars: list[Any], features: Any, params: Any) -> dict[str, Any]:
    index_by_date = {day: index for index, day in enumerate(features["date"])}
    leg = _last_up_leg(chan_result, features, index_by_date)
    parts: dict[str, Any] = {}
    close = float(bars[-1].close) if bars else None

    volumes = features["volume"].tail(20).to_numpy(dtype=float)
    baseline_volume = float(np.median(volumes)) if len(volumes) else None
    bodies = features["body"].tail(20).to_numpy(dtype=float)
    baseline_body = float(np.median(bodies)) if len(bodies) else None

    if leg is None or baseline_volume is None or baseline_volume <= 0:
        parts["volume_expansion"] = make_part(0, params.demand_volume, "missing")
    else:
        ratio = leg.volume_mean / baseline_volume if leg.volume_mean else 0.0
        if leg.return_pct <= 0:
            score_ratio = 0.0
        elif ratio >= 1.5:
            score_ratio = 1.0
        elif ratio >= 1.2:
            score_ratio = 0.8
        elif ratio >= 1.0:
            score_ratio = 0.55
        else:
            score_ratio = 0.2
        parts["volume_expansion"] = make_part(
            params.demand_volume * score_ratio, params.demand_volume,
            evidence={"ratio": round(ratio, 4), "return_pct": round(leg.return_pct, 4)})

    if leg is None:
        parts["price_performance"] = make_part(0, params.demand_price, "missing")
        parts["close_strength"] = make_part(0, params.demand_close, "missing")
    else:
        if leg.return_pct >= 0.03:
            return_ratio = 1.0
        elif leg.return_pct >= 0.015:
            return_ratio = 0.7
        elif leg.return_pct > 0:
            return_ratio = 0.4
        else:
            return_ratio = 0.0
        body_ratio = 0.0
        if leg.body_median is not None and baseline_body and baseline_body > 0:
            body_ratio = min(1.0, leg.body_median / baseline_body)
            if body_ratio < 0.7:
                body_ratio = 0.7 * body_ratio
        parts["price_performance"] = make_part(
            params.demand_price * (0.6 * return_ratio + 0.4 * body_ratio),
            params.demand_price,
            evidence={"return_pct": round(leg.return_pct, 4),
                      "body_ratio": round(body_ratio, 4)})

        location = leg.close_location_mean
        if location is None:
            parts["close_strength"] = make_part(0, params.demand_close, "missing")
        else:
            if location >= 0.65:
                location_ratio = 1.0
            elif location >= 0.5:
                location_ratio = 0.6
            else:
                location_ratio = 0.2
            if leg.upper_wick_max is not None and leg.upper_wick_max >= 0.6:
                location_ratio *= 0.7
            parts["close_strength"] = make_part(
                params.demand_close * location_ratio, params.demand_close,
                evidence={"close_location": round(location, 4),
                          "upper_wick_max": leg.upper_wick_max})

    prior_high = None
    if len(features) >= 21:
        prior_high = float(features["high"].iloc[-21:-1].max())
    zone = (getattr(chan_result, "zs_list", []) or [])
    zone_top = float(getattr(zone[-1], "zg", 0.0) or 0.0) if zone else 0.0
    breakout_ratio = 0.0
    breakout_evidence: dict[str, Any] = {"prior_high": prior_high, "zone_top": zone_top or None}
    if close is not None and prior_high is not None and close > prior_high:
        breakout_ratio += 0.5
        breakout_evidence["above_prior_high"] = True
    if close is not None and zone_top > 0 and close > zone_top:
        breakout_ratio += 0.5
        breakout_evidence["above_zone_top"] = True
    if breakout_ratio == 0.0 and prior_high is not None:
        parts["breakout"] = make_part(0, params.demand_breakout, "available", breakout_evidence)
    else:
        parts["breakout"] = make_part(
            params.demand_breakout * min(1.0, breakout_ratio), params.demand_breakout,
            evidence=breakout_evidence)

    return module_result(parts, params.minimum_completeness)
