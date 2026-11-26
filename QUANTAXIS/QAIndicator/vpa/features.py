"""VPA-specific numeric indicators; no application bootstrap, fetching or strategy decisions."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Protocol

import numpy as np
import pandas as pd


class FeatureParameters(Protocol):
    normalization_window: int
    atr_window: int
    volume_profile_window: int
    volume_profile_bins: int


def calculate_features(bars: pd.DataFrame, parameters: FeatureParameters) -> pd.DataFrame:
    """Calculate on prepare_bars output; every normalization excludes the current bar.

    Early rows and zero-range shape fractions remain missing, never backfilled.
    ATR is the simple mean of previous true ranges, not an executable stop model.
    """
    result = bars.copy(deep=True)
    spread = result["high"] - result["low"]
    body = (result["close"] - result["open"]).abs()
    previous_close = result["close"].shift(1)
    true_range = pd.concat([spread, (result["high"] - previous_close).abs(),
                            (result["low"] - previous_close).abs()], axis=1).max(axis=1)
    true_range.iloc[0] = np.nan
    window = parameters.normalization_window
    prior_volume = result["volume"].shift(1).rolling(window, min_periods=window).median()
    prior_spread = spread.shift(1).rolling(window, min_periods=window).median()
    denominator = spread.where(spread > 0)
    result["spread"] = spread
    result["body"] = body
    result["previous_close"] = previous_close
    result["relative_volume"] = result["volume"] / prior_volume.where(prior_volume > 0)
    result["relative_spread"] = spread / prior_spread.where(prior_spread > 0)
    result["relative_body"] = body / prior_spread.where(prior_spread > 0)
    result["body_fraction"] = body / denominator
    result["upper_wick_fraction"] = (result["high"] - result[["open", "close"]].max(axis=1)) / denominator
    result["lower_wick_fraction"] = (result[["open", "close"]].min(axis=1) - result["low"]) / denominator
    result["close_location"] = (result["close"] - result["low"]) / denominator
    result["atr"] = true_range.shift(1).rolling(parameters.atr_window,
                                              min_periods=parameters.atr_window).mean()
    result["single_price_bar"] = spread.eq(0)
    return result


def volume_at_price(bars: pd.DataFrame, window: int, bins: int) -> dict[str, Any]:
    """Approximate volume-at-price from daily OHLCV.

    Chapter 9 uses traded volume at each price. Daily bars only expose an OHLC
    range, so this function distributes each bar's volume uniformly across that
    range. It is an explicit approximation, never presented as tick VAP.
    """
    required = ("high", "low", "close", "volume")
    if not isinstance(bars, pd.DataFrame) or len(bars) == 0 or any(key not in bars for key in required):
        return {"status": "unavailable", "reason": "profile_inputs_missing"}
    frame = bars.tail(window)
    lows, highs = frame["low"].to_numpy(dtype=float), frame["high"].to_numpy(dtype=float)
    closes = frame["close"].to_numpy(dtype=float)
    volumes = frame["volume"].to_numpy(dtype=float)
    finite = np.isfinite(lows) & np.isfinite(highs) & np.isfinite(volumes)
    if not finite.any() or not np.isfinite(closes).all():
        return {"status": "unavailable", "reason": "profile_inputs_nonfinite"}
    low, high = float(lows[finite].min()), float(highs[finite].max())
    if not high > low or bins < 2:
        return {"status": "unavailable", "reason": "profile_price_range_invalid"}
    edges = np.linspace(low, high, bins + 1)
    histogram = np.zeros(bins, dtype=float)
    for index in range(len(frame)):
        if not finite[index] or volumes[index] <= 0:
            continue
        bar_low, bar_high, volume = float(lows[index]), float(highs[index]), float(volumes[index])
        if bar_high <= bar_low:
            position = min(bins - 1, max(0, int(np.searchsorted(edges, closes[index], side="right") - 1)))
            histogram[position] += volume
            continue
        overlaps = np.clip(np.minimum(bar_high, edges[1:]) - np.maximum(bar_low, edges[:-1]), 0, None)
        histogram += volume * overlaps / (bar_high - bar_low)
    total = float(histogram.sum())
    if total <= 0:
        return {"status": "unavailable", "reason": "profile_volume_zero"}
    positive = histogram[histogram > 0]
    baseline = float(np.median(positive))
    nodes = []
    node_by_position: dict[int, dict[str, Any]] = {}
    for position, volume in enumerate(histogram):
        if volume <= 0:
            continue
        node = {"low": float(edges[position]), "high": float(edges[position + 1]),
                "center": float((edges[position] + edges[position + 1]) / 2),
                "volume": float(volume), "share": float(volume / total),
                "high_volume": bool(baseline > 0 and volume >= baseline * 1.5)}
        nodes.append(node)
        node_by_position[position] = node
    point_of_control = node_by_position[int(np.argmax(histogram))]
    order = np.argsort(histogram)[::-1]
    accumulated, selected = 0.0, []
    for position in order:
        if histogram[position] <= 0:
            continue
        selected.append(int(position))
        accumulated += float(histogram[position])
        if accumulated / total >= 0.7:
            break
    value_area = {"low": float(edges[min(selected)]), "high": float(edges[max(selected) + 1]),
                  "volume_share": float(accumulated / total)}
    high_volume_nodes = [node for node in nodes if node["high_volume"]]
    return {
        "status": "available",
        "method": "uniform_within_daily_ohlc_range",
        "window_bars": int(len(frame)),
        "price_low": low,
        "price_high": high,
        "point_of_control": point_of_control,
        "value_area": value_area,
        "high_volume_nodes": high_volume_nodes,
        "total_volume": total,
        "note": "approximation_from_daily_ohlcv_not_tick_volume_at_price",
    }


def weekly_trend_series(bars: pd.DataFrame) -> dict[str, str]:
    """Map each completed daily bar to the trend of the last completed week.

    This is the cheap, causal per-bar form of higher_timeframe_context used by
    the forecast feature builder. It groups once instead of resampling the whole
    prefix for every event.
    """
    required = ("date", "high", "low")
    if not isinstance(bars, pd.DataFrame) or len(bars) < 20 or any(key not in bars for key in required):
        return {}
    frame = bars[list(required)].copy()
    frame["timestamp"] = pd.to_datetime(frame["date"])
    frame["week_start"] = (frame["timestamp"]
                           - pd.to_timedelta(frame["timestamp"].dt.weekday, unit="D")).dt.date
    weekly = frame.groupby("week_start", sort=True).agg(
        high=("high", "max"), low=("low", "min")).reset_index()
    order = {value: index for index, value in enumerate(weekly["week_start"])}
    trend_by_week: dict[Any, str] = {}
    for index in range(len(weekly)):
        if index == 0:
            trend_by_week[weekly.iloc[index]["week_start"]] = "undetermined"
            continue
        current, previous = weekly.iloc[index], weekly.iloc[index - 1]
        if current["high"] > previous["high"] and current["low"] > previous["low"]:
            trend_by_week[current["week_start"]] = "up"
        elif current["high"] < previous["high"] and current["low"] < previous["low"]:
            trend_by_week[current["week_start"]] = "down"
        else:
            trend_by_week[current["week_start"]] = "range"
    result: dict[str, str] = {}
    for value in frame["date"]:
        day = pd.Timestamp(value).date()
        index = order.get(day - timedelta(days=day.weekday()))
        if index is None or index < 1:
            result[str(day)] = "undetermined"
        else:
            result[str(day)] = trend_by_week[weekly.iloc[index - 1]["week_start"]]
    return result


def higher_timeframe_context(bars: pd.DataFrame) -> dict[str, Any]:
    """Completed-week trend used for the book's multi-timeframe triangulation.

    The most recent week is discarded because it may be incomplete. No intraday
    data is invented; weekly bars are aggregated only from completed daily bars.
    """
    required = ("date", "open", "high", "low", "close", "volume")
    if not isinstance(bars, pd.DataFrame) or len(bars) < 20 or any(key not in bars for key in required):
        return {"status": "unavailable", "reason": "weekly_history_missing", "timeframe": "W"}
    frame = bars[list(required)].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["week"] = frame["date"].dt.isocalendar().week.astype(int)
    frame["year"] = frame["date"].dt.isocalendar().year.astype(int)
    weekly = frame.groupby(["year", "week"], sort=True).agg(
        date=("date", "max"), open=("open", "first"), high=("high", "max"),
        low=("low", "min"), close=("close", "last"), volume=("volume", "sum"),
    ).reset_index(drop=True)
    if len(weekly) < 5:
        return {"status": "unavailable", "reason": "completed_weeks_insufficient",
                "timeframe": "W", "weeks": int(len(weekly))}
    completed = weekly.iloc[:-1]
    if len(completed) < 4:
        return {"status": "unavailable", "reason": "completed_weeks_insufficient",
                "timeframe": "W", "weeks": int(len(completed))}
    current, previous = completed.iloc[-1], completed.iloc[-2]
    tolerance = 1e-12
    if current["high"] > previous["high"] + tolerance and current["low"] > previous["low"] + tolerance:
        trend = "up"
    elif current["high"] < previous["high"] - tolerance and current["low"] < previous["low"] - tolerance:
        trend = "down"
    else:
        trend = "range"
    baseline = float(completed["volume"].iloc[-5:-1].median()) if len(completed) >= 5 else float(completed["volume"].iloc[:-1].median())
    relative_volume = float(current["volume"] / baseline) if baseline > 0 else None
    return {
        "status": "available",
        "timeframe": "W",
        "weeks": int(len(completed)),
        "trend": trend,
        "relative_volume": relative_volume,
        "last_complete_week": str(current["date"].date()),
        "note": "completed_weeks_only_partial_current_week_excluded",
    }
