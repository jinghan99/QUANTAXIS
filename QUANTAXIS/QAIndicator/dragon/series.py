"""Small numeric helpers shared by dragon indicators.

All functions accept plain sequences; ``None`` values are ignored where stated.
No function invents values for missing data.
"""
from __future__ import annotations

import math
from statistics import median as _median
from statistics import pstdev
from typing import Iterable, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar

__all__ = [
    "atr",
    "median",
    "pct_change",
    "percentile_rank",
    "rolling_max",
    "rolling_min",
    "safe_div",
    "sma",
    "stdev",
    "wilson_interval",
]


def safe_div(numerator: float, denominator: float) -> Optional[float]:
    if denominator == 0:
        return None
    value = numerator / denominator
    return value if math.isfinite(value) else None


def pct_change(previous: float, current: float) -> Optional[float]:
    if previous <= 0:
        return None
    return current / previous - 1.0


def median(values: Iterable[float]) -> Optional[float]:
    items = [float(value) for value in values]
    return _median(items) if items else None


def stdev(values: Sequence[float]) -> Optional[float]:
    return pstdev(values) if len(values) >= 2 else None


def sma(values: Sequence[float], window: int) -> list[Optional[float]]:
    """Simple moving average aligned with ``values``; warm-up is ``None``."""
    if window <= 0:
        raise ValueError("window 必须为正数")
    result: list[Optional[float]] = [None] * len(values)
    running = 0.0
    for index, value in enumerate(values):
        running += value
        if index >= window:
            running -= values[index - window]
        if index >= window - 1:
            result[index] = running / window
    return result


def rolling_max(values: Sequence[float], window: int) -> list[Optional[float]]:
    if window <= 0:
        raise ValueError("window 必须为正数")
    result: list[Optional[float]] = [None] * len(values)
    for index in range(len(values)):
        if index >= window - 1:
            result[index] = max(values[index - window + 1:index + 1])
    return result


def rolling_min(values: Sequence[float], window: int) -> list[Optional[float]]:
    if window <= 0:
        raise ValueError("window 必须为正数")
    result: list[Optional[float]] = [None] * len(values)
    for index in range(len(values)):
        if index >= window - 1:
            result[index] = min(values[index - window + 1:index + 1])
    return result


def percentile_rank(value: Optional[float], values: Sequence[Optional[float]]) -> Optional[float]:
    """Fraction of non-null values ``<= value``; ``None`` when unavailable."""
    if value is None:
        return None
    items = [float(item) for item in values if item is not None]
    if not items:
        return None
    return sum(1 for item in items if item <= value) / len(items)


def atr(bars: Sequence[Bar], window: int = 20) -> Optional[float]:
    if len(bars) < 2:
        return None
    window = max(1, min(int(window), len(bars) - 1))
    true_ranges: list[float] = []
    for previous, current in zip(bars[-window - 1:-1], bars[-window:]):
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        ))
    return sum(true_ranges) / len(true_ranges) if true_ranges else None


def wilson_interval(success: int, total: int, z: float = 1.96) -> Optional[dict]:
    """Wilson score interval for a binomial proportion."""
    if total <= 0:
        return None
    phat = success / total
    denominator = 1 + z * z / total
    centre = (phat + z * z / (2 * total)) / denominator
    margin = z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total) / denominator
    return {
        "low": max(0.0, centre - margin),
        "high": min(1.0, centre + margin),
        "method": "wilson95",
    }
