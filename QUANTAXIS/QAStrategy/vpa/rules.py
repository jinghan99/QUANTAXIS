"""Causal VPA rules: observations are not proof of an actor or a future return."""
from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any

import numpy as np
import pandas as pd

from .contracts import VPAEvent
from .parameters import VPAParameters


def confirmed_pivots(bars: pd.DataFrame, parameters: VPAParameters) -> list[dict[str, Any]]:
    """A strict pivot becomes known only after pivot_right completed bars.

    Equal-height plateaus are deliberately undetermined rather than resolved
    by future tie-breaking. structure_at also excludes pivots confirmed today.
    """
    pivots = []
    left, right = parameters.pivot_left, parameters.pivot_right
    for index in range(left, len(bars) - right):
        for kind, column in (("high", "high"), ("low", "low")):
            price = float(bars.iloc[index][column])
            neighbours = pd.concat([bars[column].iloc[index - left:index],
                                    bars[column].iloc[index + 1:index + right + 1]])
            extreme = price > neighbours.max() if kind == "high" else price < neighbours.min()
            if extreme:
                pivots.append({"kind": kind, "price": price, "bar_index": index,
                               "occurred_on": bars.iloc[index]["date"],
                               "confirmed_on": bars.iloc[index + right]["date"],
                               "confirmed_index": index + right})
    return pivots


def _zones(points: list[dict[str, Any]], tolerance: float,
           minimum_touches: int) -> list[dict[str, Any]]:
    groups: list[list[dict[str, Any]]] = []
    for point in sorted(points, key=lambda item: item["price"]):
        if not groups or point["price"] - groups[-1][0]["price"] > tolerance:
            groups.append([point])
        else:
            groups[-1].append(point)
    return [
        {"low": min(p["price"] for p in group) - tolerance,
         "high": max(p["price"] for p in group) + tolerance,
         "center": median(p["price"] for p in group), "touches": len(group),
         "known_since": max(p["confirmed_on"] for p in group)}
        for group in groups if len(group) >= minimum_touches
        and min(p["price"] for p in group) > tolerance
    ]


def structure_at(features: pd.DataFrame, pivots: list[dict[str, Any]], index: int,
                 parameters: VPAParameters) -> dict[str, Any]:
    """Use only structures known before this bar when judging its breakout."""
    row = features.iloc[index]
    atr = float(row["atr"])
    available = [point for point in pivots
                 if point["bar_index"] >= index - parameters.context_window
                 and point["confirmed_index"] < index]
    highs = [point for point in available if point["kind"] == "high"]
    lows = [point for point in available if point["kind"] == "low"]
    trend = "undetermined"
    if len(highs) >= 2 and len(lows) >= 2 and np.isfinite(atr) and atr > 0:
        tolerance = atr * parameters.zone_tolerance_atr
        higher_high = highs[-1]["price"] - highs[-2]["price"] > tolerance
        higher_low = lows[-1]["price"] - lows[-2]["price"] > tolerance
        lower_high = highs[-2]["price"] - highs[-1]["price"] > tolerance
        lower_low = lows[-2]["price"] - lows[-1]["price"] > tolerance
        trend = "up" if higher_high and higher_low else "down" if lower_high and lower_low else "range"
    support = resistance = None
    if np.isfinite(atr) and atr > 0:
        tolerance = atr * parameters.zone_tolerance_atr
        support_zones = _zones(lows, tolerance, parameters.zone_minimum_touches)
        resistance_zones = _zones(highs, tolerance, parameters.zone_minimum_touches)
        previous_close = float(row["previous_close"])
        supports = [zone for zone in support_zones if 0 < zone["low"] <= previous_close]
        resistances = [zone for zone in resistance_zones if zone["high"] >= previous_close]
        if supports:
            support = max(supports, key=lambda zone: zone["center"])
        if resistances:
            resistance = min(resistances, key=lambda zone: zone["center"])
    count = parameters.consolidation_minimum_bars
    history = features.iloc[max(0, index - count):index]
    consolidating = bool(
        support is not None and resistance is not None and len(history) == count
        and support["high"] < resistance["low"] and np.isfinite(atr) and atr > 0
        and float(history["high"].max() - history["low"].min())
        <= parameters.consolidation_maximum_width_atr * atr
    )
    return {"trend": trend, "support": support, "resistance": resistance,
            "consolidating": consolidating, "recent_confirmed_pivots": available[-8:],
            "levels_known_before": row["date"]}


def _event(row: pd.Series, index: int, kind: str, direction: str, reference: str,
           structure: dict[str, Any], *, confirm_above: float | None = None,
           confirm_below: float | None = None, invalidate_below: float | None = None,
           invalidate_above: float | None = None,
           extra: dict[str, Any] | None = None) -> VPAEvent:
    numeric_keys = ("open", "high", "low", "close", "relative_volume", "relative_spread",
                    "relative_body", "close_location", "upper_wick_fraction", "lower_wick_fraction")
    evidence = {key: float(row[key]) if pd.notna(row[key]) else None for key in numeric_keys}
    evidence.update(bar_index=index, trend=structure["trend"])
    if extra is not None:
        evidence.update(extra)
    pending = confirm_above is not None or confirm_below is not None
    status = "pending" if pending else "observed"
    return VPAEvent(
        event_id=f"{row['security_id']}:{row['date'].isoformat()}:{kind}", kind=kind,
        direction=direction, observed_on=row["date"], status=status, reference=reference,
        evidence=evidence, confirm_above=confirm_above, confirm_below=confirm_below,
        invalidate_below=invalidate_below, invalidate_above=invalidate_above,
        transitions=[{"on": row["date"].isoformat(), "status": status}],
    )


def advance_events(events: list[VPAEvent], row: pd.Series, index: int,
                   parameters: VPAParameters) -> None:
    """Advance only on subsequent completed closes; no assumed intrabar ordering."""
    close = float(row["close"])
    day = row["date"]
    for event in events:
        if event.status not in ("pending", "confirmed") or event.observed_on >= day:
            continue
        failed = ((event.invalidate_below is not None and close < event.invalidate_below)
                  or (event.invalidate_above is not None and close > event.invalidate_above))
        if failed:
            status = "failed"
        elif event.status == "confirmed":
            continue
        elif ((event.confirm_above is not None and close > event.confirm_above)
              or (event.confirm_below is not None and close < event.confirm_below)):
            status = "confirmed"
            event.confirmed_on = day
        elif index - event.evidence["bar_index"] >= parameters.confirmation_bars:
            status = "expired"
        else:
            continue
        event.status = status
        event.transitions.append({"on": day.isoformat(), "status": status})


def observe_events(row: pd.Series, structure: dict[str, Any], index: int,
                   parameters: VPAParameters, previous_events: list[VPAEvent]) -> list[VPAEvent]:
    """Observe micro patterns in their previously known structural context."""
    p = parameters
    events: list[VPAEvent] = []
    volume = float(row["relative_volume"])
    spread = float(row["relative_spread"])
    close_location = row["close_location"]
    body_fraction = row["body_fraction"]
    high_volume = volume >= p.high_volume_ratio
    low_volume = volume <= p.low_volume_ratio
    upward = row["close"] > row["open"] and row["close"] > row["previous_close"]
    downward = row["close"] < row["open"] and row["close"] < row["previous_close"]
    if high_volume and spread >= p.wide_spread_ratio and body_fraction >= p.directional_body_fraction:
        if upward and close_location >= p.high_close_location:
            events.append(_event(row, index, "upward_price_volume_confirmation", "bullish",
                                 "ch04.confirmation", structure))
        if downward and close_location <= p.low_close_location:
            events.append(_event(row, index, "downward_price_volume_confirmation", "bearish",
                                 "ch04.confirmation", structure))
    if low_volume and spread >= p.wide_spread_ratio:
        events.append(_event(row, index, "low_volume_expansion", "neutral",
                             "ch04.anomaly", structure))
    if high_volume and row["relative_body"] <= p.narrow_body_ratio:
        events.append(_event(row, index, "effort_without_progress", "neutral",
                             "ch04.anomaly", structure))
    if (high_volume and body_fraction <= p.doji_body_fraction
            and row["upper_wick_fraction"] >= p.doji_wick_fraction
            and row["lower_wick_fraction"] >= p.doji_wick_fraction):
        events.append(_event(row, index, "high_volume_long_legged_doji", "neutral",
                             "ch06.candles", structure))
    lower_rejection = (row["lower_wick_fraction"] >= p.long_wick_fraction
                       and body_fraction <= p.small_body_fraction)
    upper_rejection = (row["upper_wick_fraction"] >= p.long_wick_fraction
                       and body_fraction <= p.small_body_fraction)
    for shape, present in (("lower_wick_rejection", lower_rejection),
                           ("upper_wick_rejection", upper_rejection)):
        if present:
            events.append(_event(row, index, shape, "neutral", "ch06.candles", structure))
    support, resistance = structure["support"], structure["resistance"]
    near_support = support is not None and row["low"] <= support["high"] and row["high"] >= support["low"]
    near_resistance = (resistance is not None and row["high"] >= resistance["low"]
                       and row["low"] <= resistance["high"])
    extreme_volume = volume >= p.ultra_volume_ratio and spread >= p.wide_spread_ratio
    if (high_volume and structure["trend"] == "down" and near_support
            and close_location >= p.high_close_location and (lower_rejection or extreme_volume)):
        kind = "downtrend_climax_candidate" if extreme_volume else "stopping_volume_bullish_candidate"
        events.append(_event(row, index, kind, "bullish", "ch05_06.reversal", structure,
                             confirm_above=float(row["high"]), invalidate_below=float(row["low"]),
                             extra={"zone": support}))
    if (high_volume and structure["trend"] == "up" and near_resistance
            and close_location <= p.low_close_location and (upper_rejection or extreme_volume)):
        kind = "uptrend_climax_candidate" if extreme_volume else "stopping_volume_bearish_candidate"
        events.append(_event(row, index, kind, "bearish", "ch05_06.reversal", structure,
                             confirm_below=float(row["low"]), invalidate_above=float(row["high"]),
                             extra={"zone": resistance}))
    if (resistance is not None and high_volume and upward
            and close_location >= p.high_close_location
            and row["previous_close"] <= resistance["high"] < row["close"]):
        events.append(_event(row, index, "upward_breakout", "bullish", "ch07.breakout", structure,
                             confirm_above=resistance["high"], invalidate_below=resistance["low"],
                             extra={"zone": resistance}))
    if (support is not None and high_volume and downward
            and close_location <= p.low_close_location
            and row["previous_close"] >= support["low"] > row["close"]):
        events.append(_event(row, index, "downward_breakout", "bearish", "ch07.breakout", structure,
                             confirm_below=support["low"], invalidate_above=support["high"],
                             extra={"zone": support}))
    root_kinds = {"upward_breakout", "downward_breakout", "downtrend_climax_candidate",
                  "uptrend_climax_candidate", "stopping_volume_bullish_candidate",
                  "stopping_volume_bearish_candidate"}
    parents = [event for event in previous_events
               if event.kind in root_kinds and event.status == "confirmed"
               and event.confirmed_on is not None and event.confirmed_on < row["date"]
               and index - event.evidence["bar_index"] <= p.context_window]
    # Test the most recently confirmed structural event, not an arbitrary old one.
    parent = max(parents, key=lambda event: (event.confirmed_on, event.observed_on, event.event_id)) if parents else None
    if parent is not None and low_volume and row["relative_body"] <= p.narrow_body_ratio:
        pending_test = any(event.status == "pending" and event.evidence.get("parent_event_id") == parent.event_id
                           for event in previous_events)
        zone = parent.evidence["zone"]
        touching = row["low"] <= zone["high"] and row["high"] >= zone["low"]
        extra = {"parent_event_id": parent.event_id, "zone": zone}
        if not pending_test and touching:
            if parent.direction == "bullish" and row["close"] >= zone["low"] and close_location >= 0.5:
                events.append(_event(row, index, "supply_test", "bullish", "ch05.test", structure,
                                     confirm_above=float(row["high"]), invalidate_below=float(row["low"]), extra=extra))
            if parent.direction == "bearish" and row["close"] <= zone["high"] and close_location <= 0.5:
                events.append(_event(row, index, "demand_test", "bearish", "ch05.test", structure,
                                     confirm_below=float(row["low"]), invalidate_above=float(row["high"]), extra=extra))
    return events


def summarize_outlook(events: list[VPAEvent], structure: dict[str, Any], row: pd.Series,
                      recent_start: date, parameters: VPAParameters) -> dict[str, Any]:
    """Conditional direction with explicit opposing evidence, never calibrated odds."""
    recent = [event for event in events if event.status in ("confirmed", "observed")
              and date.fromisoformat(event.transitions[-1]["on"]) >= recent_start]
    bullish = [event.event_id for event in recent if event.direction == "bullish"]
    bearish = [event.event_id for event in recent if event.direction == "bearish"]
    if bullish and bearish:
        bias, strength = "undetermined", "conflicting"
    elif bullish:
        bias, strength = "bullish", "supported"
    elif bearish:
        bias, strength = "bearish", "supported"
    else:
        bias = "range" if structure["consolidating"] else "undetermined"
        strength = "limited"
    if bool(row["single_price_bar"]):
        bias, strength = "undetermined", "limited"
    confirmed_bulls = any(event.status == "confirmed" and event.direction == "bullish" for event in recent)
    confirmed_bears = any(event.status == "confirmed" and event.direction == "bearish" for event in recent)
    if strength == "conflicting":
        stage = "undetermined"
    elif confirmed_bulls and structure["trend"] != "up":
        stage = "accumulation_candidate"
    elif confirmed_bears and structure["trend"] != "down":
        stage = "distribution_candidate"
    elif structure["trend"] == "up":
        stage = "markup"
    elif structure["trend"] == "down":
        stage = "markdown"
    else:
        stage = "range" if structure["consolidating"] else "undetermined"
    support, resistance = structure["support"], structure["resistance"]
    scenarios: dict[str, Any] = {}
    for direction, zone in (("bullish", resistance), ("bearish", support)):
        if zone is None:
            scenarios[direction] = {"status": "unavailable", "reason": "previously_confirmed_zone_missing"}
            continue
        upward = direction == "bullish"
        scenarios[direction] = {
            "status": "conditional", "price_basis": "qfq_at_declared_anchor",
            "trigger": {"field": "completed_close", "operator": ">" if upward else "<",
                        "price": zone["high"] if upward else zone["low"]},
            "minimum_relative_volume": parameters.high_volume_ratio,
            "invalidation": {"field": "completed_close", "operator": "<" if upward else ">",
                             "price": zone["low"] if upward else zone["high"]},
            "requires_subsequent_close_confirmation": True,
        }
    if support is not None and resistance is not None and support["high"] < resistance["low"]:
        scenarios["range"] = {"status": "conditional", "price_basis": "qfq_at_declared_anchor",
                              "lower_boundary": support["low"], "upper_boundary": resistance["high"],
                              "invalidation": "completed close outside either boundary"}
    else:
        scenarios["range"] = {"status": "unavailable", "reason": "separated_support_resistance_missing"}
    return {"bias": bias, "evidence_strength": strength, "stage_hypothesis": stage,
            "bullish_evidence": bullish, "bearish_evidence": bearish,
            "pending_evidence": [event.event_id for event in events if event.status == "pending"],
            "scenarios": scenarios, "probability": None, "expected_return": None,
            "evaluation_horizons": list(parameters.evaluation_horizons),
            "horizon_forecasts": None, "validation_status": "not_market_validated"}
