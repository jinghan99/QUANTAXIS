"""Causal VPA rules: observations are not proof of an actor or a future return."""
from __future__ import annotations

from datetime import date, datetime, time
from statistics import median
from typing import Any

import numpy as np
import pandas as pd

from .contracts import VPAEvent
from .features import higher_timeframe_context, volume_at_price
from .parameters import VPAParameters


def confirmed_pivots(bars: pd.DataFrame, parameters: VPAParameters) -> list[dict[str, Any]]:
    """A strict isolated pivot becomes known only after pivot_right completed bars.

    The book's isolated pivot is a three-bar reversal: a high pivot needs both
    the middle high and the middle low above both neighbours; a low pivot needs
    both below both neighbours. Equal-height plateaus remain undetermined.
    structure_at also excludes pivots confirmed today.
    """
    pivots = []
    left, right = parameters.pivot_left, parameters.pivot_right
    for index in range(left, len(bars) - right):
        window = bars.iloc[index - left:index + right + 1]
        neighbours = pd.concat([window.iloc[:left], window.iloc[left + 1:]])
        high, low = float(bars.iloc[index]["high"]), float(bars.iloc[index]["low"])
        neighbours_high, neighbours_low = neighbours["high"], neighbours["low"]
        if high > neighbours_high.max() and low > neighbours_low.max():
            pivots.append({"kind": "high", "price": high, "bar_index": index,
                           "occurred_on": bars.iloc[index]["date"],
                           "confirmed_on": bars.iloc[index + right]["date"],
                           "confirmed_index": index + right})
        if low < neighbours_low.min() and high < neighbours_high.min():
            pivots.append({"kind": "low", "price": low, "bar_index": index,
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
         "known_since": max(p["confirmed_on"] for p in group),
         "first_known": min(p["confirmed_on"] for p in group),
         "source": "confirmed_pivot", "provisional": False}
        for group in groups if len(group) >= minimum_touches
        and min(p["price"] for p in group) > tolerance
    ]


def _provisional_zone(point: dict[str, Any], tolerance: float) -> dict[str, Any]:
    return {"low": point["price"] - tolerance, "high": point["price"] + tolerance,
            "center": point["price"], "touches": 1,
            "known_since": point["confirmed_on"], "first_known": point["confirmed_on"],
            "source": "provisional_isolated_pivot", "provisional": True}


def _zone_quality(zone: dict[str, Any], profile: dict[str, Any]) -> float:
    quality = min(1.0, 0.25 + 0.2 * max(0, int(zone.get("touches", 1)) - 1))
    if profile.get("status") == "available":
        for node in profile.get("high_volume_nodes", []):
            overlap = min(float(zone["high"]), node["high"]) - max(float(zone["low"]), node["low"])
            if overlap > 0:
                quality = min(1.0, quality + 0.25)
                break
    return quality


def _patterns(points: list[dict[str, Any]], support: dict[str, Any] | None,
              resistance: dict[str, Any] | None, tolerance: float) -> list[dict[str, Any]]:
    """Candidate classic patterns from previously confirmed pivots only."""
    high_points = [point for point in points if point["kind"] == "high"]
    low_points = [point for point in points if point["kind"] == "low"]
    patterns: list[dict[str, Any]] = []

    def touches(zone: dict[str, Any] | None, items: list[dict[str, Any]]) -> int:
        if zone is None:
            return 0
        return sum(1 for point in items if zone["low"] <= point["price"] <= zone["high"])

    resistance_touches = touches(resistance, high_points)
    support_touches = touches(support, low_points)
    higher_lows = (len(low_points) >= 2
                   and low_points[-1]["price"] - low_points[-2]["price"] > tolerance)
    lower_highs = (len(high_points) >= 2
                   and high_points[-2]["price"] - high_points[-1]["price"] > tolerance)
    if resistance_touches >= 3:
        patterns.append({"name": "triple_top", "direction": "bearish",
                         "touches": resistance_touches, "status": "candidate"})
    if support_touches >= 3:
        patterns.append({"name": "triple_bottom", "direction": "bullish",
                         "touches": support_touches, "status": "candidate"})
    if resistance_touches >= 2 and higher_lows:
        patterns.append({"name": "ascending_triangle", "direction": "bullish",
                         "touches": resistance_touches, "status": "candidate"})
    if support_touches >= 2 and lower_highs:
        patterns.append({"name": "descending_triangle", "direction": "bearish",
                         "touches": support_touches, "status": "candidate"})
    if higher_lows and lower_highs:
        patterns.append({"name": "symmetrical_triangle", "direction": "neutral",
                         "touches": max(resistance_touches, support_touches), "status": "candidate"})
    return patterns


def structure_at(features: pd.DataFrame, pivots: list[dict[str, Any]], index: int,
                 parameters: VPAParameters, *, include_weekly: bool = False,
                 include_profile: bool = False) -> dict[str, Any]:
    """Use only structures known before this bar when judging its breakout.

    The weekly aggregation is requested only for the final decision snapshot;
    per-bar event detection does not need it and avoids repeated resampling.
    """
    row = features.iloc[index]
    atr = float(row["atr"])
    previous_close = float(row["previous_close"])
    known = [point for point in pivots if point["confirmed_index"] < index]
    context = [point for point in known
               if point["bar_index"] >= index - parameters.context_window]
    zone_points = [point for point in known
                   if point["bar_index"] >= index - parameters.zone_lookback]
    trend = "undetermined"
    if len(context) >= 4 and np.isfinite(atr) and atr > 0:
        highs = [point for point in context if point["kind"] == "high"]
        lows = [point for point in context if point["kind"] == "low"]
        if len(highs) >= 2 and len(lows) >= 2:
            tolerance = atr * parameters.zone_tolerance_atr
            higher_high = highs[-1]["price"] - highs[-2]["price"] > tolerance
            higher_low = lows[-1]["price"] - lows[-2]["price"] > tolerance
            lower_high = highs[-2]["price"] - highs[-1]["price"] > tolerance
            lower_low = lows[-2]["price"] - lows[-1]["price"] > tolerance
            trend = "up" if higher_high and higher_low else "down" if lower_high and lower_low else "range"

    support = resistance = None
    support_zones: list[dict[str, Any]] = []
    resistance_zones: list[dict[str, Any]] = []
    tolerance = atr * parameters.zone_tolerance_atr if np.isfinite(atr) and atr > 0 else 0.0
    if tolerance > 0:
        high_points = [point for point in zone_points if point["kind"] == "high"]
        low_points = [point for point in zone_points if point["kind"] == "low"]
        support_zones = _zones(low_points, tolerance, parameters.zone_minimum_touches)
        resistance_zones = _zones(high_points, tolerance, parameters.zone_minimum_touches)
        supports = [zone for zone in support_zones if 0 < zone["low"] <= previous_close]
        resistances = [zone for zone in resistance_zones if zone["high"] >= previous_close]
        if supports:
            support = max(supports, key=lambda zone: zone["center"])
        if resistances:
            resistance = min(resistances, key=lambda zone: zone["center"])
        # The book's isolated high/low pivot itself marks the first boundary.
        # A single confirmed pivot is a provisional level, never merged with a
        # multi-touch zone or invented when no pivot exists.
        if support is None and low_points:
            candidate = max(low_points, key=lambda point: (point["bar_index"], point["price"]))
            if candidate["price"] <= previous_close:
                support = _provisional_zone(candidate, tolerance)
        if resistance is None and high_points:
            candidate = max(high_points, key=lambda point: (point["bar_index"], point["price"]))
            if candidate["price"] >= previous_close:
                resistance = _provisional_zone(candidate, tolerance)

    # Volume-at-price is only needed when an OHLCV profile can fill a missing
    # boundary. Avoid recomputing the histogram for every bar once pivot zones
    # already exist.
    profile: dict[str, Any] = {"status": "not_requested"}
    if include_profile or support is None or resistance is None:
        profile = volume_at_price(features.iloc[:index + 1], parameters.volume_profile_window,
                                  parameters.volume_profile_bins)
    if profile.get("status") == "available" and tolerance > 0:
        nodes = profile.get("high_volume_nodes", [])
        if support is None:
            below = [node for node in nodes if node["center"] <= previous_close]
            if below:
                node = max(below, key=lambda item: item["center"])
                support = {"low": node["low"], "high": node["high"], "center": node["center"],
                           "touches": 1, "known_since": row["date"], "first_known": row["date"],
                           "source": "volume_profile_hvn", "provisional": True}
        if resistance is None:
            above = [node for node in nodes if node["center"] >= previous_close]
            if above:
                node = min(above, key=lambda item: item["center"])
                resistance = {"low": node["low"], "high": node["high"], "center": node["center"],
                              "touches": 1, "known_since": row["date"], "first_known": row["date"],
                              "source": "volume_profile_hvn", "provisional": True}
    if support is not None:
        support["quality"] = _zone_quality(support, profile)
    if resistance is not None:
        resistance["quality"] = _zone_quality(resistance, profile)

    count = parameters.consolidation_minimum_bars
    history = features.iloc[max(0, index - count):index]
    prior = features.iloc[max(0, index - count * 2):max(0, index - count)]
    volume_ratio = None
    if len(history) == count and history["volume"].notna().all():
        baseline = float(prior["volume"].median()) if len(prior) >= max(3, count // 2) else None
        if baseline is not None and baseline > 0:
            volume_ratio = float(history["volume"].mean() / baseline)
    width = float(history["high"].max() - history["low"].min()) if len(history) else None
    consolidating = bool(
        support is not None and resistance is not None and len(history) == count
        and support["high"] < resistance["low"] and np.isfinite(atr) and atr > 0
        and width is not None
        and width <= parameters.consolidation_maximum_width_atr * atr
        and (volume_ratio is None or volume_ratio <= parameters.consolidation_maximum_volume_ratio)
    )
    range_duration = 0
    if consolidating and np.isfinite(atr) and atr > 0:
        limit = parameters.consolidation_maximum_width_atr * atr
        for position in range(index - 1, max(-1, index - parameters.zone_lookback) - 1, -1):
            sample = features.iloc[max(0, position - count + 1):position + 1]
            if len(sample) < count or float(sample["high"].max() - sample["low"].min()) > limit:
                break
            range_duration += 1
    patterns = _patterns(zone_points, support, resistance, tolerance) if tolerance > 0 else []
    weekly = (higher_timeframe_context(features.iloc[:index + 1]) if include_weekly
              else {"status": "not_requested", "timeframe": "W"})
    return {"trend": trend, "support": support, "resistance": resistance,
            "consolidating": consolidating, "consolidation_volume_ratio": volume_ratio,
            "consolidation_width_atr": (width / atr) if width is not None and np.isfinite(atr) and atr > 0 else None,
            "range_duration_bars": range_duration,
            "patterns": patterns,
            "volume_profile": profile,
            "higher_timeframe": weekly,
            "recent_confirmed_pivots": context[-8:],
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


def _recent(events: list[VPAEvent], kinds: set[str], index: int, window: int) -> list[VPAEvent]:
    return [event for event in events if event.kind in kinds
            and event.status in ("observed", "confirmed", "pending")
            and int(event.evidence.get("bar_index", -10 ** 9)) >= index - window]


def _new_signal(events: list[VPAEvent], kind: str, index: int, window: int) -> bool:
    return not any(event.kind == kind
                   and int(event.evidence.get("bar_index", -10 ** 9)) >= index - window
                   for event in events)


def _price_volume_series(features: pd.DataFrame, index: int,
                         parameters: VPAParameters) -> dict[str, float | None]:
    window = parameters.divergence_window
    if index - window < 0:
        return {"price_change": None, "volume_ratio": None}
    close_now, close_then = float(features.iloc[index]["close"]), float(features.iloc[index - window]["close"])
    volumes = features.iloc[index - window + 1:index + 1]["volume"].to_numpy(dtype=float)
    if close_then <= 0 or len(volumes) < 4 or not np.isfinite(volumes).all():
        return {"price_change": None, "volume_ratio": None}
    half = len(volumes) // 2
    first, second = float(volumes[:half].mean()), float(volumes[half:].mean())
    return {"price_change": close_now / close_then - 1,
            "volume_ratio": second / first if first > 0 else None}


def _failed_test_event(row: pd.Series, index: int, parent: VPAEvent, structure: dict[str, Any],
                       parameters: VPAParameters, events: list[VPAEvent]) -> VPAEvent | None:
    zone = parent.evidence.get("zone")
    if not isinstance(zone, dict):
        return None
    touching = row["low"] <= zone["high"] and row["high"] >= zone["low"]
    if not touching or float(row["relative_volume"]) < parameters.high_volume_ratio:
        return None
    kind = "failed_supply_test" if parent.direction == "bullish" else "failed_demand_test"
    direction = "bearish" if parent.direction == "bullish" else "bullish"
    if not _new_signal(events, kind, index, parameters.sequence_window):
        return None
    return _event(row, index, kind, direction, "ch05.test", structure,
                  extra={"parent_event_id": parent.event_id, "zone": zone,
                         "reason": "return_to_zone_on_high_volume"})


def observe_events(row: pd.Series, structure: dict[str, Any], index: int,
                   parameters: VPAParameters, previous_events: list[VPAEvent],
                   features: pd.DataFrame | None = None) -> list[VPAEvent]:
    """Observe micro patterns in their previously known structural context."""
    p = parameters
    events: list[VPAEvent] = []
    volume = float(row["relative_volume"])
    spread = float(row["relative_spread"])
    close_location = row["close_location"]
    body_fraction = row["body_fraction"]
    if pd.isna(close_location) or pd.isna(body_fraction):
        return events
    high_volume = volume >= p.high_volume_ratio
    low_volume = volume <= p.low_volume_ratio
    upward = row["close"] > row["open"] and row["close"] > row["previous_close"]
    downward = row["close"] < row["open"] and row["close"] < row["previous_close"]
    bearish_body = row["close"] < row["open"]
    support, resistance = structure["support"], structure["resistance"]
    near_support = support is not None and row["low"] <= support["high"] and row["high"] >= support["low"]
    near_resistance = (resistance is not None and row["high"] >= resistance["low"]
                       and row["low"] <= resistance["high"])

    # Chapter 4: single-bar confirmation or anomaly.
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
    elif low_volume and body_fraction >= p.directional_body_fraction:
        events.append(_event(row, index, "high_body_low_volume_anomaly", "neutral",
                             "ch04.anomaly", structure))
    if high_volume and row["relative_body"] <= p.narrow_body_ratio:
        events.append(_event(row, index, "effort_without_progress", "neutral",
                             "ch04.anomaly", structure))
        if upward and (structure["trend"] == "up" or near_resistance):
            events.append(_event(row, index, "distribution_warning", "bearish",
                                 "ch04.anomaly", structure,
                                 extra={"reason": "high_volume_low_body_after_advance"}))
        elif bearish_body and (structure["trend"] == "down" or near_support):
            events.append(_event(row, index, "absorption_strength", "bullish",
                                 "ch04.anomaly", structure,
                                 extra={"reason": "high_volume_low_body_at_support"}))

    # Chapter 6: shooting star, hammer/hanging man and long-legged doji.
    long_upper = row["upper_wick_fraction"] >= p.long_wick_fraction
    long_lower = row["lower_wick_fraction"] >= p.long_wick_fraction
    small_body = body_fraction <= p.small_body_fraction
    if long_upper and small_body and close_location <= 0.5:
        events.append(_event(row, index, "shooting_star", "bearish", "ch06.candles", structure,
                             extra={"volume_class": "high" if high_volume else "low" if low_volume else "average"}))
    if long_lower and small_body and close_location >= 0.5:
        kind = "hanging_man" if structure["trend"] == "up" else "hammer"
        direction = "bearish" if kind == "hanging_man" else "bullish"
        events.append(_event(row, index, kind, direction, "ch06.candles", structure,
                             extra={"volume_class": "high" if high_volume else "low" if low_volume else "average"}))
    if (body_fraction <= p.doji_body_fraction
            and row["upper_wick_fraction"] >= p.doji_wick_fraction
            and row["lower_wick_fraction"] >= p.doji_wick_fraction):
        kind = "high_volume_long_legged_doji" if high_volume else "low_volume_long_legged_doji"
        events.append(_event(row, index, kind, "neutral", "ch06.candles", structure))
    lower_rejection = long_lower and small_body
    upper_rejection = long_upper and small_body
    for shape, present in (("lower_wick_rejection", lower_rejection),
                           ("upper_wick_rejection", upper_rejection)):
        if present:
            events.append(_event(row, index, shape, "neutral", "ch06.candles", structure))

    # Chapter 5/6: potential stopping volume, climax and repeated sequences.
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

    # Chapter 7: completed breakout, false breakout and retest/failed test.
    if (resistance is not None and upward
            and close_location >= p.high_close_location
            and row["previous_close"] <= resistance["high"] < row["close"]):
        if high_volume:
            events.append(_event(row, index, "upward_breakout", "bullish", "ch07.breakout", structure,
                                 confirm_above=resistance["high"], invalidate_below=resistance["low"],
                                 extra={"zone": resistance}))
        elif not low_volume:
            events.append(_event(row, index, "false_breakout_up", "bearish", "ch07.breakout", structure,
                                 invalidate_above=resistance["high"],
                                 extra={"zone": resistance, "reason": "breakout_without_volume"}))
    if (support is not None and downward
            and close_location <= p.low_close_location
            and row["previous_close"] >= support["low"] > row["close"]):
        if high_volume:
            events.append(_event(row, index, "downward_breakout", "bearish", "ch07.breakout", structure,
                                 confirm_below=support["low"], invalidate_above=support["high"],
                                 extra={"zone": support}))
        elif not low_volume:
            events.append(_event(row, index, "false_breakout_down", "bullish", "ch07.breakout", structure,
                                 invalidate_below=support["low"],
                                 extra={"zone": support, "reason": "breakout_without_volume"}))

    root_kinds = {"upward_breakout", "downward_breakout", "downtrend_climax_candidate",
                  "uptrend_climax_candidate", "stopping_volume_bullish_candidate",
                  "stopping_volume_bearish_candidate"}
    parents = [event for event in previous_events
               if event.kind in root_kinds and event.status == "confirmed"
               and event.confirmed_on is not None and event.confirmed_on < row["date"]
               and index - event.evidence["bar_index"] <= p.context_window]
    parent = max(parents, key=lambda event: (event.confirmed_on, event.observed_on, event.event_id)) if parents else None
    if parent is not None:
        failed = _failed_test_event(row, index, parent, structure, p, previous_events)
        if failed is not None:
            events.append(failed)
        zone = parent.evidence["zone"]
        touching = row["low"] <= zone["high"] and row["high"] >= zone["low"]
        pending_test = any(event.status == "pending" and event.evidence.get("parent_event_id") == parent.event_id
                           for event in previous_events)
        extra = {"parent_event_id": parent.event_id, "zone": zone}
        if not pending_test and low_volume and row["relative_body"] <= p.narrow_body_ratio and touching:
            if parent.direction == "bullish" and row["close"] >= zone["low"] and close_location >= 0.5:
                events.append(_event(row, index, "supply_test", "bullish", "ch05.test", structure,
                                     confirm_above=float(row["high"]), invalidate_below=float(row["low"]), extra=extra))
            if parent.direction == "bearish" and row["close"] <= zone["high"] and close_location <= 0.5:
                events.append(_event(row, index, "demand_test", "bearish", "ch05.test", structure,
                                     confirm_below=float(row["low"]), invalidate_above=float(row["high"]), extra=extra))

    # Chapter 6: repeated rejection at one price area is stronger than one bar.
    volume_high = volume >= p.high_volume_ratio
    for current_kind, sequence_kind, direction in (
            ({"shooting_star", "upper_wick_rejection"}, "selling_climax_sequence", "bearish"),
            ({"hammer", "hanging_man", "lower_wick_rejection"}, "buying_climax_sequence", "bullish")):
        recent = _recent([event for event in previous_events if event.kind in current_kind]
                         + [event for event in events if event.kind in current_kind],
                         current_kind, index, p.sequence_window)
        atr_value = float(row["atr"]) if "atr" in row.index and pd.notna(row["atr"]) else 0.0
        tolerance = max(atr_value * p.zone_tolerance_atr, float(row["high"] - row["low"]) * 0.5, 1e-9)
        unique: dict[int, VPAEvent] = {}
        for event in recent:
            if abs(float(event.evidence.get("high", row["high"])) - float(row["high"])) <= tolerance:
                unique.setdefault(int(event.evidence.get("bar_index", -1)), event)
        same = list(unique.values())
        count = len(same)
        if 2 <= count <= 3 and volume_high and _new_signal(previous_events, sequence_kind, index, p.sequence_window):
            events.append(_event(row, index, sequence_kind, direction, "ch05_06.reversal", structure,
                                 extra={"sequence_count": count,
                                        "related_event_ids": [event.event_id for event in same]}))

    # Chapter 4: multi-bar confirmation or anomaly (the book's second level).
    if features is not None:
        series = _price_volume_series(features, index, p)
        change, volume_ratio = series["price_change"], series["volume_ratio"]
        if change is not None and volume_ratio is not None:
            if change > 0 and volume_ratio >= 1.0 / p.divergence_volume_ratio:
                if _new_signal(previous_events, "uptrend_volume_confirmation", index, p.divergence_window):
                    events.append(_event(row, index, "uptrend_volume_confirmation", "bullish",
                                         "ch04.confirmation", structure,
                                         extra={"window": p.divergence_window, "price_change": change,
                                                "volume_ratio": volume_ratio}))
            elif change < 0 and volume_ratio >= 1.0 / p.divergence_volume_ratio:
                if _new_signal(previous_events, "downtrend_volume_confirmation", index, p.divergence_window):
                    events.append(_event(row, index, "downtrend_volume_confirmation", "bearish",
                                         "ch04.confirmation", structure,
                                         extra={"window": p.divergence_window, "price_change": change,
                                                "volume_ratio": volume_ratio}))
            elif change > 0 and volume_ratio <= p.divergence_volume_ratio:
                if _new_signal(previous_events, "uptrend_volume_divergence", index, p.divergence_window):
                    events.append(_event(row, index, "uptrend_volume_divergence", "bearish",
                                         "ch04.anomaly", structure,
                                         extra={"window": p.divergence_window, "price_change": change,
                                                "volume_ratio": volume_ratio}))
            elif change < 0 and volume_ratio <= p.divergence_volume_ratio:
                if _new_signal(previous_events, "downtrend_volume_divergence", index, p.divergence_window):
                    events.append(_event(row, index, "downtrend_volume_divergence", "bullish",
                                         "ch04.anomaly", structure,
                                         extra={"window": p.divergence_window, "price_change": change,
                                                "volume_ratio": volume_ratio}))
    return events


def _parse_instant(value: Any) -> datetime:
    """Accept date-only daily event stamps and full intraday datetimes."""
    text = str(value)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.combine(date.fromisoformat(text), time.min)


def summarize_outlook(events: list[VPAEvent], structure: dict[str, Any], row: pd.Series,
                      recent_start: date | datetime, parameters: VPAParameters) -> dict[str, Any]:
    """Conditional direction with explicit opposing evidence, never calibrated odds."""
    recent_start_dt = (recent_start if isinstance(recent_start, datetime)
                       else datetime.combine(recent_start, time.min))
    if recent_start_dt.tzinfo is not None:
        recent_start_dt = recent_start_dt.replace(tzinfo=None)
    recent = []
    for event in events:
        on = _parse_instant(event.transitions[-1]["on"])
        if on.tzinfo is not None:
            on = on.replace(tzinfo=None)
        if event.status in ("confirmed", "observed") and on >= recent_start_dt:
            recent.append(event)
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
            "zone_source": zone.get("source"), "zone_provisional": bool(zone.get("provisional")),
            "zone_quality": zone.get("quality"),
            "requires_subsequent_close_confirmation": True,
        }
    if support is not None and resistance is not None and support["high"] < resistance["low"]:
        scenarios["range"] = {"status": "conditional", "price_basis": "qfq_at_declared_anchor",
                              "lower_boundary": support["low"], "upper_boundary": resistance["high"],
                              "invalidation": "completed close outside either boundary"}
    else:
        scenarios["range"] = {"status": "unavailable", "reason": "separated_support_resistance_missing"}
    weekly = structure.get("higher_timeframe") or {"status": "unavailable"}
    weekly_trend = weekly.get("trend") if weekly.get("status") == "available" else None
    if weekly_trend is None or structure["trend"] == "undetermined":
        alignment = "unknown"
    elif weekly_trend == structure["trend"]:
        alignment = "aligned_up" if weekly_trend == "up" else "aligned_down" if weekly_trend == "down" else "range"
    else:
        alignment = "conflict"
    return {"bias": bias, "evidence_strength": strength, "stage_hypothesis": stage,
            "bullish_evidence": bullish, "bearish_evidence": bearish,
            "pending_evidence": [event.event_id for event in events if event.status == "pending"],
            "scenarios": scenarios, "patterns": structure.get("patterns", []),
            "multi_timeframe": {"daily_trend": structure["trend"], "weekly_trend": weekly_trend,
                                "weekly": weekly, "alignment": alignment},
            "volume_profile": structure.get("volume_profile"),
            "probability": None, "expected_return": None,
            "evaluation_horizons": list(parameters.evaluation_horizons),
            "horizon_forecasts": None, "alerts": None,
            "validation_status": "not_market_validated"}
