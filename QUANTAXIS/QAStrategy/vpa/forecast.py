"""Walk-forward event-conditional probabilities and user-facing alerts.

Design goals, in order:

1. Predictive skill is measured out of sample, not on the same events used to
   estimate a bucket.
2. Overfitting is controlled by pre-specified theory buckets, empirical-Bayes
   shrinkage, a small L2 logistic challenger, a complexity penalty, and a
   mandatory base-rate fallback when no bucket beats the base rate.
3. No bar after the decision bar is used. A test outcome is only included when
   its full horizon has completed.
"""
from __future__ import annotations

from math import exp, log, sqrt
from statistics import median
from typing import Any

import numpy as np
import pandas as pd

from .contracts import VPAEvent
from .features import higher_timeframe_context, volume_at_price, weekly_trend_series
from .parameters import VPAParameters


_EVENT_FAMILY = {
    "upward_price_volume_confirmation": "bullish_continuation",
    "uptrend_volume_confirmation": "bullish_continuation",
    "upward_breakout": "bullish_continuation",
    "supply_test": "bullish_test",
    "hammer": "bullish_reversal",
    "buying_climax_sequence": "bullish_reversal",
    "downtrend_climax_candidate": "bullish_reversal",
    "stopping_volume_bullish_candidate": "bullish_reversal",
    "absorption_strength": "bullish_reversal",
    "downtrend_volume_divergence": "bullish_reversal",
    "false_breakout_down": "bullish_reversal",
    "downward_price_volume_confirmation": "bearish_continuation",
    "downtrend_volume_confirmation": "bearish_continuation",
    "downward_breakout": "bearish_continuation",
    "demand_test": "bearish_test",
    "shooting_star": "bearish_reversal",
    "hanging_man": "bearish_reversal",
    "selling_climax_sequence": "bearish_reversal",
    "uptrend_climax_candidate": "bearish_reversal",
    "stopping_volume_bearish_candidate": "bearish_reversal",
    "distribution_warning": "bearish_reversal",
    "uptrend_volume_divergence": "bearish_reversal",
    "failed_supply_test": "bearish_reversal",
    "false_breakout_up": "bearish_reversal",
    "failed_demand_test": "bullish_reversal",
}

# Fixed before seeing results. Simpler buckets win unless a more complex bucket
# beats them by a margin; this is the anti-overfitting selection rule.
_COMPLEXITY_PENALTY = {
    "base_rate": 0.0,
    "high_quality_direction": 0.01,
    "event_direction": 0.005,
    "all_directional_events": 0.005,
    "event_family": 0.01,
    "event_kind": 0.02,
    "logistic": 0.03,
}

_STRUCTURAL_KINDS = frozenset({
    "upward_breakout", "downward_breakout", "supply_test", "demand_test",
    "failed_supply_test", "failed_demand_test", "downtrend_climax_candidate",
    "uptrend_climax_candidate", "stopping_volume_bullish_candidate",
    "stopping_volume_bearish_candidate", "selling_climax_sequence",
    "buying_climax_sequence", "false_breakout_up", "false_breakout_down",
})


def _event_quality(event: VPAEvent, feature_row: list[float],
                   parameters: VPAParameters) -> int:
    """Pre-registered book-quality score, not a fitted weight.

    +1 structural event, +1 high/ultra volume, +1 known support/resistance
    zone, +1 weekly trend aligned with the event direction.
    """
    score = 1 if event.kind in _STRUCTURAL_KINDS else 0
    volume = event.evidence.get("relative_volume")
    if volume is not None and float(volume) >= parameters.high_volume_ratio:
        score += 1
    if isinstance(event.evidence.get("zone"), dict):
        score += 1
    weekly_sign = feature_row[1]
    direction_sign = 1.0 if event.direction == "bullish" else -1.0
    if weekly_sign != 0 and weekly_sign == direction_sign:
        score += 1
    return score


def _wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total <= 0:
        return 0.0, 1.0
    ratio = successes / total
    denominator = 1 + z * z / total
    centre = (ratio + z * z / (2 * total)) / denominator
    margin = z * sqrt(ratio * (1 - ratio) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def _event_bar(event: VPAEvent) -> int:
    try:
        return int(event.evidence.get("bar_index", -1))
    except (TypeError, ValueError):
        return -1


def _event_family(event: VPAEvent) -> str | None:
    return _EVENT_FAMILY.get(event.kind)


def _matured(event: VPAEvent, horizon: int, index: int) -> bool:
    bar = _event_bar(event)
    return 0 <= bar <= index - horizon


def _base_prefix(close: np.ndarray, horizon: int, index: int) -> np.ndarray:
    """prefix[t] = number of up outcomes among completed labels 0..t-1."""
    prefix = np.zeros(index + 1, dtype=float)
    limit = max(0, index - horizon + 1)
    total = 0.0
    for start in range(limit):
        total += 1.0 if close[start + horizon] > close[start] else 0.0
        prefix[start + 1] = total
    for position in range(limit + 1, index + 1):
        prefix[position] = total
    return prefix


def _base_probability(prefix: np.ndarray, at: int, horizon: int) -> float:
    limit = min(len(prefix) - 1, at - horizon + 1)
    if limit <= 0 or prefix[limit] <= 0:
        return 0.5
    return float(prefix[limit] / limit)


def _outcome(close: np.ndarray, start: int, horizon: int, index: int) -> float | None:
    if start < 0 or start + horizon > index or close[start] <= 0:
        return None
    return float(close[start + horizon] / close[start] - 1)


def _metrics(records: list[tuple[float, float, float]], horizon: int) -> dict[str, Any]:
    """records: (prediction, outcome, baseline_prediction).

    Overlapping horizon outcomes are dependent, so the significance test uses a
    Newey-West/HAC standard error with horizon-1 lags instead of a naive t-test.
    """
    if not records:
        return {"status": "insufficient_samples", "sample_size": 0}
    prediction = np.array([item[0] for item in records], dtype=float)
    outcome = np.array([item[1] for item in records], dtype=float)
    baseline = np.array([item[2] for item in records], dtype=float)
    brier = float(np.mean((prediction - outcome) ** 2))
    base_brier = float(np.mean((baseline - outcome) ** 2))
    clipped = np.clip(prediction, 1e-6, 1 - 1e-6)
    log_loss = float(-np.mean(outcome * np.log(clipped) + (1 - outcome) * np.log(1 - clipped)))
    difference = (prediction - outcome) ** 2 - (baseline - outcome) ** 2
    mean_difference = float(np.mean(difference))
    if len(difference) > 1:
        centred = difference - mean_difference
        long_run = float(np.dot(centred, centred) / len(centred))
        for lag in range(1, min(horizon, len(centred) - 1)):
            covariance = float(np.dot(centred[lag:], centred[:-lag]) / (len(centred) - lag))
            long_run += 2 * (1 - lag / horizon) * covariance
        error = sqrt(max(long_run, 0.0) / len(centred))
        t_stat = float(-mean_difference / error) if error > 0 else 0.0
    else:
        t_stat = 0.0
    return {
        "status": "available",
        "sample_size": len(records),
        "brier_score": brier,
        "brier_baseline": base_brier,
        "brier_skill_score": (1 - brier / base_brier) if base_brier > 0 else 0.0,
        "brier_skill_t": t_stat,
        "hac_lags": max(0, min(horizon - 1, len(records) - 2)),
        "log_loss": log_loss,
        "accuracy": float(np.mean((prediction >= 0.5) == (outcome > 0.5))),
    }


def _frequency_bucket(events: list[VPAEvent], horizon: int, index: int,
                      parameters: VPAParameters, close: np.ndarray,
                      prefix: np.ndarray) -> dict[str, Any] | None:
    """Expanding-window walk-forward frequency, implemented in one pass.

    The previous O(n^2) implementation recomputed the training set for every
    test event. With 1,600+ events and three horizons that dominated runtime.
    This version advances a training pointer and keeps only matured outcomes.
    """
    records: list[tuple[float, float, float]] = []
    ordered = sorted([event for event in events if _event_bar(event) >= 0], key=_event_bar)
    outcomes = {event.event_id: _outcome(close, _event_bar(event), horizon, index)
                for event in ordered}
    train_end = 0
    ups = 0
    training_count = 0
    for test_event in ordered:
        test_bar = _event_bar(test_event)
        if test_bar + horizon > index:
            continue
        while train_end < len(ordered):
            candidate = ordered[train_end]
            candidate_bar = _event_bar(candidate)
            if candidate_bar + horizon > test_bar:
                break
            value = outcomes.get(candidate.event_id)
            if value is not None:
                training_count += 1
                ups += 1 if value > 0 else 0
            train_end += 1
        if training_count < parameters.minimum_forecast_samples:
            continue
        base = _base_probability(prefix, test_bar, horizon)
        prediction = (ups + parameters.forecast_shrinkage * base) / (
            training_count + parameters.forecast_shrinkage)
        outcome = outcomes.get(test_event.event_id)
        if outcome is None:
            continue
        records.append((prediction, 1.0 if outcome > 0 else 0.0, base))
    if not records:
        return None
    return _metrics(records, horizon)


def _current_frequency(events: list[VPAEvent], horizon: int, index: int,
                       parameters: VPAParameters, close: np.ndarray,
                       prefix: np.ndarray) -> dict[str, Any]:
    matured = [event for event in events if _matured(event, horizon, index)]
    if not matured:
        return {"status": "insufficient_samples", "sample_size": 0}
    outcomes = [_outcome(close, _event_bar(event), horizon, index) for event in matured]
    outcomes = [value for value in outcomes if value is not None]
    if not outcomes:
        return {"status": "insufficient_samples", "sample_size": 0}
    ups = sum(1 for value in outcomes if value > 0)
    downs = sum(1 for value in outcomes if value < 0)
    flats = len(outcomes) - ups - downs
    base = _base_probability(prefix, index, horizon)
    posterior = (ups + parameters.forecast_shrinkage * base) / (
        len(outcomes) + parameters.forecast_shrinkage)
    remaining = max(0.0, 1.0 - posterior)
    directional = downs + flats
    down_probability = remaining * (downs / directional) if directional else 0.0
    flat_probability = remaining - down_probability
    low, high = _wilson(ups, len(outcomes))
    return {
        "status": "available",
        "sample_size": len(outcomes),
        "raw_up_probability": ups / len(outcomes),
        "up_probability": posterior,
        "down_probability": down_probability,
        "flat_probability": flat_probability,
        "up_interval_95": [low, high],
        "base_up_probability": base,
        "shrinkage_weight": len(outcomes) / (len(outcomes) + parameters.forecast_shrinkage),
        "mean_return": float(np.mean(outcomes)),
        "median_return": float(median(outcomes)),
        "best_return": float(max(outcomes)),
        "worst_return": float(min(outcomes)),
    }


def _daily_trend(close: np.ndarray, bar: int) -> int:
    reference = max(0, bar - 20)
    if close[reference] <= 0:
        return 0
    change = close[bar] / close[reference] - 1
    return 1 if change > 0 else -1 if change < 0 else 0


def _event_features(features: pd.DataFrame, event: VPAEvent,
                    parameters: VPAParameters,
                    weekly_trends: dict[str, str] | None = None) -> list[float] | None:
    bar = _event_bar(event)
    if bar < parameters.normalization_window or bar >= len(features):
        return None
    close = features["close"].to_numpy(dtype=float)
    direction = 1.0 if event.direction == "bullish" else -1.0
    daily = float(_daily_trend(close, bar))
    weekly_trend = ((weekly_trends or {}).get(str(features.iloc[bar]["date"]))
                    or higher_timeframe_context(features.iloc[:bar + 1]).get("trend"))
    weekly_sign = (1.0 if weekly_trend == "up" else -1.0
                   if weekly_trend == "down" else 0.0)
    profile = volume_at_price(features.iloc[:bar + 1], parameters.volume_profile_window,
                              parameters.volume_profile_bins)
    point = (profile.get("point_of_control") or {}).get("center") if profile.get("status") == "available" else None
    location = 1.0 if point is not None and close[bar] >= point else -1.0 if point is not None else 0.0
    volume = features.iloc[bar].get("relative_volume")
    if volume is None or pd.isna(volume):
        prior = features["volume"].iloc[max(0, bar - parameters.normalization_window):bar]
        baseline = float(prior.median()) if len(prior) else 0.0
        volume = float(features.iloc[bar]["volume"] / baseline) if baseline > 0 else 1.0
    volume_class = (1.0 if float(volume) >= parameters.high_volume_ratio
                    else -1.0 if float(volume) <= parameters.low_volume_ratio else 0.0)
    return [direction, weekly_sign, daily, location, volume_class, direction * weekly_sign]


def _fit_logistic(matrix: np.ndarray, labels: np.ndarray,
                  parameters: VPAParameters) -> np.ndarray:
    weights = np.zeros(matrix.shape[1], dtype=float)
    count = max(1, len(labels))
    for _ in range(parameters.logistic_iterations):
        linear = np.clip(matrix @ weights, -30, 30)
        probability = 1.0 / (1.0 + np.exp(-linear))
        gradient = matrix.T @ (probability - labels) / count
        penalty = parameters.logistic_l2 * weights / count
        penalty[0] = 0.0  # do not shrink the intercept
        weights -= 0.1 * (gradient + penalty)
    return weights


def _predict_logistic(weights: np.ndarray, row: list[float]) -> float:
    linear = float(np.dot(weights, [1.0] + row))
    return 1.0 / (1.0 + exp(-max(-30.0, min(30.0, linear))))


def _logistic_challenger(feature_rows: dict[str, list[float]], events: list[VPAEvent],
                         horizon: int, index: int, parameters: VPAParameters,
                         close: np.ndarray, prefix: np.ndarray) -> dict[str, Any] | None:
    usable = sorted([event for event in events if event.event_id in feature_rows
                     and _event_bar(event) >= 0], key=_event_bar)
    records: list[tuple[float, float, float]] = []
    weights: np.ndarray | None = None
    last_fit_bar = -10 ** 9
    for test_event in usable:
        test_bar = _event_bar(test_event)
        if test_bar + horizon > index:
            continue
        training = [event for event in usable
                    if _event_bar(event) < test_bar
                    and _event_bar(event) + horizon <= test_bar]
        if len(training) < parameters.minimum_forecast_samples:
            continue
        # Refitting every event is unnecessary for a slowly changing expanding
        # window and dominated runtime on 1,600+ events. Predictions between
        # refits still use only outcomes matured before an earlier test event.
        if weights is None or test_bar - last_fit_bar >= parameters.logistic_refit_interval:
            matrix = np.array([[1.0] + feature_rows[event.event_id] for event in training], dtype=float)
            labels = np.array([1.0 if (_outcome(close, _event_bar(event), horizon, index) or 0) > 0 else 0.0
                               for event in training], dtype=float)
            weights = _fit_logistic(matrix, labels, parameters)
            last_fit_bar = test_bar
        prediction = _predict_logistic(weights, feature_rows[test_event.event_id])
        outcome = _outcome(close, test_bar, horizon, index)
        if outcome is None:
            continue
        records.append((prediction, 1.0 if outcome > 0 else 0.0,
                        _base_probability(prefix, test_bar, horizon)))
    if not records:
        return None
    return _metrics(records, horizon)


def _current_base(close: np.ndarray, horizon: int, index: int) -> dict[str, Any]:
    """Unconditional base distribution using only completed horizons."""
    returns = [_outcome(close, start, horizon, index) for start in range(max(0, index - horizon + 1))]
    values = [value for value in returns if value is not None]
    if not values:
        return {"status": "insufficient_samples", "sample_size": 0}
    ups = sum(1 for value in values if value > 0)
    downs = sum(1 for value in values if value < 0)
    flats = len(values) - ups - downs
    return {
        "status": "available", "sample_size": len(values),
        "raw_up_probability": ups / len(values), "up_probability": ups / len(values),
        "down_probability": downs / len(values), "flat_probability": flats / len(values),
        "up_interval_95": list(_wilson(ups, len(values))),
        "base_up_probability": ups / len(values), "shrinkage_weight": 1.0,
        "mean_return": float(np.mean(values)), "median_return": float(median(values)),
        "best_return": float(max(values)), "worst_return": float(min(values)),
    }


def _fit_current_logistic(feature_rows: dict[str, list[float]], events: list[VPAEvent],
                          horizon: int, index: int, parameters: VPAParameters,
                          close: np.ndarray) -> tuple[np.ndarray | None, int]:
    matured = [event for event in events if event.event_id in feature_rows
               and _event_bar(event) + horizon <= index]
    if len(matured) < parameters.minimum_forecast_samples:
        return None, len(matured)
    matrix = np.array([[1.0] + feature_rows[event.event_id] for event in matured], dtype=float)
    labels = np.array([1.0 if (_outcome(close, _event_bar(event), horizon, index) or 0) > 0 else 0.0
                       for event in matured], dtype=float)
    return _fit_logistic(matrix, labels, parameters), len(matured)


def forecast_horizons(features: pd.DataFrame, events: list[VPAEvent],
                      parameters: VPAParameters, index: int) -> dict[str, Any]:
    """Walk-forward rise/fall probabilities for the current completed signal."""
    close = features["close"].to_numpy(dtype=float)
    recent = [event for event in events
              if event.status in ("observed", "confirmed", "pending")
              and 0 <= _event_bar(event) <= index
              and index - _event_bar(event) <= parameters.event_lookback]
    directional = [event for event in recent if event.direction in ("bullish", "bearish")]
    directional.sort(key=lambda event: (_event_bar(event), event.status == "confirmed", event.event_id))
    signal = directional[-1] if directional else None
    weekly_trends = weekly_trend_series(features)
    feature_rows = {event.event_id: row for event in events
                    if event.direction in ("bullish", "bearish")
                    for row in [_event_features(features, event, parameters, weekly_trends)]
                    if row is not None}
    quality = {event.event_id: _event_quality(event, feature_rows[event.event_id], parameters)
               for event in events if event.event_id in feature_rows}
    high_quality = [event for event in events if quality.get(event.event_id, 0) >= 2]

    horizons: dict[str, Any] = {}
    for horizon in parameters.evaluation_horizons:
        prefix = _base_prefix(close, horizon, index)
        base_now = _base_probability(prefix, index, horizon)
        buckets: list[tuple[str, list[VPAEvent]]] = []
        if signal is not None:
            family = _event_family(signal)
            buckets = [
                ("event_kind", [event for event in events if event.kind == signal.kind]),
                ("event_family", [event for event in events
                                  if family is not None and _event_family(event) == family]),
                ("high_quality_direction", [event for event in high_quality
                                            if event.direction == signal.direction]),
                ("event_direction", [event for event in events if event.direction == signal.direction]),
                ("all_directional_events", [event for event in events
                                            if event.direction in ("bullish", "bearish")]),
            ]
        candidates: list[dict[str, Any]] = [{
            "model": "base_rate", "basis": "base_rate",
            "sample_size": sum(1 for event in events if _matured(event, horizon, index)),
            "oos": {"status": "reference", "sample_size": 0, "brier_skill_score": 0.0},
            "selection_score": 0.0, "selectable": True,
        }]
        for name, bucket in buckets:
            if not bucket or not any(_matured(event, horizon, index) for event in bucket):
                continue
            oos = _frequency_bucket(bucket, horizon, index, parameters, close, prefix)
            if oos is None:
                continue
            candidates.append({
                "model": "frequency", "basis": name,
                "sample_size": sum(1 for event in bucket if _matured(event, horizon, index)),
                "oos": oos,
                # Only the pre-registered high-quality direction bucket may be
                # selected; kind/family/plain direction remain diagnostics.
                "selection_score": oos["brier_skill_score"] - _COMPLEXITY_PENALTY[name],
                "selectable": name == "high_quality_direction",
            })
        logistic_oos = _logistic_challenger(feature_rows, events, horizon, index,
                                            parameters, close, prefix)
        if logistic_oos is not None:
            candidates.append({
                "model": "logistic", "basis": "regularized_book_features",
                "sample_size": sum(1 for event in events if _matured(event, horizon, index)),
                "oos": logistic_oos,
                "selection_score": logistic_oos["brier_skill_score"] - _COMPLEXITY_PENALTY["logistic"],
                "selectable": True,
            })
        eligible = [item for item in candidates
                    if item.get("selectable") and (item["model"] == "base_rate"
                    or (item["oos"].get("sample_size", 0) >= parameters.minimum_oos_samples
                        and item["oos"].get("brier_skill_score", 0.0) >= parameters.minimum_oos_skill
                        and item["oos"].get("brier_skill_t", 0.0) >= parameters.minimum_oos_t))]
        selected = max(eligible, key=lambda item: item["selection_score"])
        bucket = next((items for name, items in buckets if name == selected["basis"]), [])
        current = (_current_frequency(bucket, horizon, index, parameters, close, prefix)
                   if selected["model"] == "frequency" else None)
        if (selected["basis"] == "high_quality_direction"
                and (signal is None or quality.get(signal.event_id, 0) < 2)):
            current = None
        if selected["model"] == "logistic":
            weights, count = _fit_current_logistic(feature_rows, events, horizon, index,
                                                   parameters, close)
            current = None
            if weights is not None and signal is not None and signal.event_id in feature_rows:
                prediction = _predict_logistic(weights, feature_rows[signal.event_id])
                current = {"status": "available", "sample_size": count,
                           "raw_up_probability": prediction, "up_probability": prediction,
                           "down_probability": 1 - prediction, "flat_probability": 0.0,
                           "up_interval_95": _wilson(int(round(prediction * count)), count),
                           "base_up_probability": base_now,
                           "shrinkage_weight": 1.0}
        if selected["model"] == "base_rate" or current is None or current.get("status") != "available":
            current = _current_base(close, horizon, index)
            selected = candidates[0]
        current = dict(current)
        validated = (selected["model"] != "base_rate"
                     and selected["oos"].get("brier_skill_score", 0) > 0)
        t_stat = float(selected["oos"].get("brier_skill_t", 0) or 0)
        grade = ("strong" if t_stat >= 1.96 else "marginal" if validated else "none")
        current.update({
            "horizon": horizon,
            "selected_model": selected["model"],
            "basis": selected["basis"],
            "base_up_probability": base_now,
            "edge": (current["up_probability"] - base_now),
            "predictive_status": ("validated_out_of_sample" if validated
                                  else "no_validated_edge_base_rate"),
            "evidence_grade": grade,
            "validation_status": "walk_forward_out_of_sample",
            "candidates": candidates,
            "oos": selected["oos"],
        })
        horizons[str(horizon)] = current

    available = [item for item in horizons.values() if item.get("status") == "available"]
    probability = None
    if available:
        # Pre-registered order: the shortest validated horizon is the headline.
        # We do not pick the horizon with the highest OOS score, which would be
        # another selection step on the same sample.
        chosen = next((horizons[str(horizon)] for horizon in parameters.evaluation_horizons
                       if horizon in horizons
                       and horizons[str(horizon)].get("predictive_status") == "validated_out_of_sample"),
                      available[0])
        probability = {
            "horizon": chosen["horizon"],
            "direction": "up" if chosen["up_probability"] >= chosen["down_probability"] else "down",
            "up_probability": chosen["up_probability"],
            "down_probability": chosen["down_probability"],
            "sample_size": chosen["sample_size"],
            "basis": chosen["basis"],
            "model": chosen["selected_model"],
            "edge": chosen.get("edge"),
            "oos_skill": chosen.get("oos", {}).get("brier_skill_score"),
            "oos_t": chosen.get("oos", {}).get("brier_skill_t"),
            "predictive_status": chosen.get("predictive_status"),
            "evidence_grade": chosen.get("evidence_grade"),
            "validation_status": "walk_forward_out_of_sample",
        }
    validated = any(item.get("predictive_status") == "validated_out_of_sample"
                    for item in horizons.values())
    return {
        "status": "available" if available else "insufficient_samples",
        "signal": None if signal is None else {
            "event_id": signal.event_id, "kind": signal.kind, "family": _event_family(signal),
            "direction": signal.direction, "observed_on": signal.observed_on.isoformat(),
            "status": signal.status, "quality": quality.get(signal.event_id, 0),
        },
        "horizons": horizons,
        "probability": probability,
        "method": "walk_forward_event_conditional_with_regularized_logistic_challenger",
        "validation_status": ("walk_forward_out_of_sample_validated" if validated
                              else "no_validated_edge_base_rate"),
        "notes": [
            "Each out-of-sample prediction is made using only events whose horizon ended before that test event.",
            "Frequency buckets use empirical-Bayes shrinkage toward the expanding-window base rate.",
            "The logistic challenger uses six pre-specified book features and L2 regularization.",
            "A complexity penalty and a base-rate fallback prevent selecting small-sample noise.",
            "Entry reference is the signal close; next-open execution is not modeled here.",
            "No guarantee of future return.",
        ],
    }


_ALERT_SEVERITY = {
    "selling_climax_sequence": "critical",
    "buying_climax_sequence": "critical",
    "failed_supply_test": "critical",
    "failed_demand_test": "critical",
    "false_breakout_up": "warning",
    "false_breakout_down": "warning",
    "uptrend_volume_divergence": "warning",
    "downtrend_volume_divergence": "warning",
    "distribution_warning": "warning",
    "absorption_strength": "warning",
    "shooting_star": "warning",
    "hanging_man": "warning",
    "hammer": "info",
    "high_volume_long_legged_doji": "warning",
    "low_volume_long_legged_doji": "info",
    "upward_breakout": "warning",
    "downward_breakout": "warning",
    "supply_test": "info",
    "demand_test": "info",
    "uptrend_volume_confirmation": "info",
    "downtrend_volume_confirmation": "info",
    "stopping_volume_bullish_candidate": "warning",
    "stopping_volume_bearish_candidate": "warning",
    "downtrend_climax_candidate": "critical",
    "uptrend_climax_candidate": "critical",
}


def _zone_text(zone: Any) -> str:
    if not isinstance(zone, dict):
        return ""
    try:
        return f"区间 {float(zone['low']):.2f}–{float(zone['high']):.2f}"
    except (KeyError, TypeError, ValueError):
        return ""


def _message(event: VPAEvent) -> str:
    zone = event.evidence.get("zone")
    area = _zone_text(zone)
    count = event.evidence.get("sequence_count")
    reason = event.evidence.get("reason")
    messages = {
        "selling_climax_sequence": f"放量止涨序列：{count or 2} 根高位长上影/低实体K线，{area}；警惕派发尾声。",
        "buying_climax_sequence": f"放量止跌序列：{count or 2} 根低位长下影/低实体K线，{area}；关注吸筹确认。",
        "failed_supply_test": f"供给测试失败：价格放量回到{area}，卖压未清除，突破计划可能延后。",
        "failed_demand_test": f"需求测试失败：价格放量回到{area}，买盘仍在，下跌计划可能延后。",
        "false_breakout_up": f"向上突破缺少成交量确认，{area}；按书中规则视为潜在伪突破。",
        "false_breakout_down": f"向下突破缺少成交量确认，{area}；按书中规则视为潜在伪突破。",
        "uptrend_volume_divergence": "价格上行但成交量收缩，投入与产出背离；上涨持续性存疑。",
        "downtrend_volume_divergence": "价格下行且成交量收缩，卖压可能衰竭；关注止跌确认。",
        "distribution_warning": f"放量低实体阳线（{area or '趋势高位'}）：高位换手但价格无进展，警惕派发。",
        "absorption_strength": f"放量低实体阴线（{area or '趋势低位'}）：低位有承接，关注吸筹。",
        "shooting_star": f"射击十字星：{area or '当前价位'}出现长上影，价格行为偏弱。",
        "hanging_man": "吊人线：上涨趋势中出现长下影，放量时是潜在弱势信号。",
        "hammer": "锤头线：下跌后出现长下影，价格行为偏强，仍需后续收盘确认。",
        "high_volume_long_legged_doji": "高量长腿十字：多空剧烈争夺，方向未定，等待后续K线。",
        "low_volume_long_legged_doji": "低量长腿十字：宽幅波动却缺少成交量，符合书中的异常/操纵提示。",
        "upward_breakout": f"向上突破{area}并被成交量确认，等待后续收盘站稳。",
        "downward_breakout": f"向下突破{area}并被成交量确认，等待后续收盘跌破。",
        "supply_test": f"缩量回测{area}：供给测试进行中，等待收盘确认。",
        "demand_test": f"缩量回测{area}：需求测试进行中，等待收盘确认。",
        "uptrend_volume_confirmation": "多根K线价格上行且成交量放大，趋势得到量价确认。",
        "downtrend_volume_confirmation": "多根K线价格下行且成交量放大，趋势得到量价确认。",
        "stopping_volume_bullish_candidate": f"放量止跌候选：{area}出现承接，等待后续收盘确认。",
        "stopping_volume_bearish_candidate": f"放量止涨候选：{area}出现抛压，等待后续收盘确认。",
        "downtrend_climax_candidate": f"买入高峰候选：{area}出现极高成交量止跌，等待确认。",
        "uptrend_climax_candidate": f"抛售高峰候选：{area}出现极高成交量止涨，等待确认。",
    }
    text = messages.get(event.kind, f"{event.kind}：{event.direction}信号。")
    if reason == "breakout_without_volume":
        text += " 成交量未达到高量门槛。"
    return text


def build_alerts(events: list[VPAEvent], structure: dict[str, Any], forecast: dict[str, Any],
                 row: pd.Series, index: int, parameters: VPAParameters) -> dict[str, Any]:
    """Recent actionable alerts with explicit confirmation and invalidation."""
    cutoff = index - parameters.event_lookback
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    probability = forecast.get("probability") if isinstance(forecast, dict) else None
    for event in events:
        bar = _event_bar(event)
        if bar < cutoff or event.kind not in _ALERT_SEVERITY or event.status == "expired":
            continue
        key = event.event_id
        if key in seen:
            continue
        seen.add(key)
        severity = _ALERT_SEVERITY[event.kind]
        if event.kind in ("hammer", "shooting_star"):
            volume = float(event.evidence.get("relative_volume") or 0)
            if volume >= parameters.high_volume_ratio:
                severity = "warning"
        items.append({
            "alert_id": f"alert:{event.event_id}",
            "event_id": event.event_id,
            "kind": event.kind,
            "severity": severity,
            "direction": event.direction,
            "status": event.status,
            "observed_on": event.observed_on.isoformat(),
            "confirmed_on": event.confirmed_on.isoformat() if event.confirmed_on else None,
            "message": _message(event),
            "action": "等待后续收盘确认" if event.status == "pending" else "观察价格与成交量是否延续",
            "trigger": ({"above": event.confirm_above} if event.confirm_above is not None
                        else {"below": event.confirm_below} if event.confirm_below is not None else None),
            "invalidation": ({"below": event.invalidate_below} if event.invalidate_below is not None
                             else {"above": event.invalidate_above} if event.invalidate_above is not None else None),
            "relative_volume": event.evidence.get("relative_volume"),
            "reference": event.reference,
            "probability": (probability if probability is not None
                            and event.direction in ("bullish", "bearish")
                            and ("up" if event.direction == "bullish" else "down")
                            == probability.get("direction") else None),
        })
    if (probability is not None and probability.get("edge") is not None
            and probability.get("predictive_status") == "validated_out_of_sample"
            and abs(probability["edge"]) >= 0.10):
        items.append({
            "alert_id": f"alert:probability-edge:{row['date'].isoformat()}",
            "event_id": None,
            "kind": "probability_edge",
            "severity": "info",
            "direction": probability["direction"],
            "status": "observed",
            "observed_on": row["date"].isoformat(),
            "confirmed_on": None,
            "message": (f"走样本外历史同类信号 {probability['horizon']} 日上涨概率 "
                        f"{probability['up_probability']:.1%}，相对基准偏离 {probability['edge']:+.1%}；"
                        "仅作研究参考。"),
            "action": "核对样本量与样本外 Brier 技能分，不将研究频率当作保证",
            "trigger": None, "invalidation": None, "relative_volume": None,
            "reference": "ch11.synthesis",
            "probability": probability,
        })
    priority = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda item: (priority.get(item["severity"], 3), item["observed_on"]), reverse=False)
    items = items[:12]
    summary = {key: sum(1 for item in items if item["severity"] == key)
               for key in ("critical", "warning", "info")}
    summary["total"] = len(items)
    return {"generated_on": row["date"].isoformat(), "items": items, "summary": summary,
            "validation_status": "research_alerts_not_trade_instructions"}
