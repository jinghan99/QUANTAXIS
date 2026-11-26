"""Pure factor calculations for the market trend ranking boards.

No database access and no strategy decisions live here. The caller supplies
valid, ascending QFQ closes and a versioned :class:`TrendProfile`.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

from .params import TrendProfile

ANNUALIZATION = 250.0
SLOPE_FLOOR = -2.0
SLOPE_CAP = 3.0


def clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def percentile(values: Sequence[float], quantile: float) -> float:
    """Linear-interpolated percentile, matching numpy's default convention."""
    if not values:
        raise ValueError("values must not be empty")
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be in 0..1")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def winsorize(values: Iterable[float], low: float, high: float) -> list[float]:
    """Clip values to the requested percentile band."""
    ordered = [float(value) for value in values]
    if not ordered:
        return []
    low_value = percentile(ordered, low)
    high_value = percentile(ordered, high)
    return [clip(value, low_value, high_value) for value in ordered]


def linear_slope_r2(values: Sequence[float]) -> tuple[float, float]:
    """OLS slope and R² for y against x = 0..n-1."""
    count = len(values)
    if count < 2:
        return 0.0, 0.0
    x_mean = (count - 1) / 2.0
    y_mean = sum(values) / count
    sxx = sum((index - x_mean) ** 2 for index in range(count))
    sxy = sum((index - x_mean) * (value - y_mean)
              for index, value in enumerate(values))
    syy = sum((value - y_mean) ** 2 for value in values)
    if sxx <= 0 or syy <= 0:
        return 0.0, 0.0
    slope = sxy / sxx
    r2 = slope * slope * sxx / syy
    return slope, max(0.0, min(1.0, r2))


def compute_factor1(closes: Sequence[float], window: int,
                    min_valid: int) -> dict | None:
    """Log-price regression slope × R², annualized and clipped."""
    tail = [float(value) for value in closes[-window:] if value and value > 0]
    if len(tail) < min_valid:
        return None
    logs = [math.log(value) for value in tail]
    slope, r2 = linear_slope_r2(logs)
    annual = slope * ANNUALIZATION
    clipped = clip(annual, SLOPE_FLOOR, SLOPE_CAP)
    factor = clipped * r2
    return {
        "f1": factor,
        "slope": slope,
        "slope_annual": clipped,
        "slope_annual_raw": annual,
        "r2": r2,
    }


def compute_factor2(closes: Sequence[float], window: int) -> dict | None:
    """Signed Kaufman efficiency ratio over ``window`` differences."""
    if len(closes) < window + 1:
        return None
    tail = [float(value) for value in closes[-(window + 1):]]
    if any(value <= 0 for value in tail):
        return None
    logs = [math.log(value) for value in tail]
    net = logs[-1] - logs[0]
    path = sum(abs(logs[index] - logs[index - 1])
               for index in range(1, len(logs)))
    efficiency = abs(net) / path if path > 0 else 0.0
    direction = 1.0 if net > 0 else -1.0 if net < 0 else 0.0
    return {
        "f2": direction * efficiency,
        "er": efficiency,
        "net_log": net,
    }


def _ma(values: Sequence[float], period: int, offset: int = 0) -> float | None:
    end = len(values) - offset
    start = end - period
    if start < 0:
        return None
    return sum(values[start:end]) / period


def compute_factor3(closes: Sequence[float], profile: TrendProfile) -> dict | None:
    """Four binary moving-average structure conditions, score / 4."""
    if len(closes) < profile.min_bars:
        return None
    values = [float(value) for value in closes]
    close = values[-1]
    if close <= 0:
        return None
    ma5 = _ma(values, 5)
    ma10 = _ma(values, 10)
    ma20 = _ma(values, 20)
    if ma5 is None or ma10 is None or ma20 is None:
        return None

    if profile.board_kind == "long_60":
        ma60 = _ma(values, 60)
        ma60_prev = _ma(values, 60, offset=5)
        if ma60 is None or ma60_prev is None:
            return None
        conditions = (
            close > ma20,
            ma5 > ma10 > ma20,
            ma20 > ma60,
            ma60 > ma60_prev,
        )
        moving = {"ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60}
    else:
        ma20_prev = _ma(values, 20, offset=5)
        ma5_prev = _ma(values, 5, offset=3)
        if ma20_prev is None or ma5_prev is None:
            return None
        conditions = (
            close > ma5,
            ma5 > ma10 > ma20,
            ma20 > ma20_prev,
            ma5 > ma5_prev,
        )
        moving = {"ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": None}

    score = sum(1 for condition in conditions if condition)
    return {**moving, "ma_score": score / 4.0, "ma_points": score}


def compute_factors(closes: Sequence[float], profile: TrendProfile) -> tuple[dict | None, str | None]:
    """Return all three factors or ``(None, reason)``."""
    if len(closes) < profile.min_bars:
        return None, "insufficient_bars"
    factor1 = compute_factor1(closes, profile.window, profile.min_valid)
    if factor1 is None:
        return None, "factor1_insufficient"
    factor2 = compute_factor2(closes, profile.window)
    if factor2 is None:
        return None, "factor2_insufficient"
    factor3 = compute_factor3(closes, profile)
    if factor3 is None:
        return None, "factor3_insufficient"
    return {
        **factor1,
        "f2": factor2["f2"],
        "er": factor2["er"],
        **factor3,
        "f3": factor3["ma_score"],
    }, None


def percent_ranks(values: Sequence[float]) -> list[float]:
    """Cross-sectional percentile rank in 0..1, averaging ties."""
    count = len(values)
    if count == 0:
        return []
    ordered = sorted(enumerate(float(value) for value in values),
                     key=lambda item: item[1])
    ranks = [0.0] * count
    index = 0
    while index < count:
        end = index
        while (end + 1 < count
               and ordered[end + 1][1] == ordered[index][1]):
            end += 1
        average = (index + end) / 2.0
        normalized = 0.5 if count == 1 else average / (count - 1)
        for position in range(index, end + 1):
            ranks[ordered[position][0]] = normalized
        index = end + 1
    return ranks


def ema_next(previous: float | None, current: float, alpha: float) -> float:
    if previous is None:
        return current
    return alpha * current + (1.0 - alpha) * previous
