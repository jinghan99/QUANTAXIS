"""Trailing VPA features; no application bootstrap, fetching or strategy decisions."""
from __future__ import annotations
from typing import Protocol
import numpy as np
import pandas as pd

class FeatureParameters(Protocol):
    normalization_window: int
    atr_window: int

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
