"""Compatibility delegates; computations live in their responsibility packages."""
from __future__ import annotations
from typing import Any
import pandas as pd
from .components import component


def prepare_bars(context: Any, stock: Any, parameters: Any) -> pd.DataFrame:
    return component("QAData", "validation").prepare_bars(context, stock, parameters)


def calculate_features(bars: pd.DataFrame, parameters: Any) -> pd.DataFrame:
    return component("QAIndicator", "features").calculate_features(bars, parameters)
