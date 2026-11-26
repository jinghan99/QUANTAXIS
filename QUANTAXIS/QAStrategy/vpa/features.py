"""Compatibility delegates; computations live in their responsibility packages."""
from __future__ import annotations
from typing import Any
import pandas as pd
from .components import component


def prepare_bars(context: Any, stock: Any, parameters: Any) -> pd.DataFrame:
    return component("QAData", "validation").prepare_bars(context, stock, parameters)


def calculate_features(bars: pd.DataFrame, parameters: Any) -> pd.DataFrame:
    return component("QAIndicator", "features").calculate_features(bars, parameters)


def volume_at_price(bars: pd.DataFrame, window: int, bins: int) -> dict[str, Any]:
    return component("QAIndicator", "features").volume_at_price(bars, window, bins)


def higher_timeframe_context(bars: pd.DataFrame) -> dict[str, Any]:
    return component("QAIndicator", "features").higher_timeframe_context(bars)


def weekly_trend_series(bars: pd.DataFrame) -> dict[str, str]:
    return component("QAIndicator", "features").weekly_trend_series(bars)
