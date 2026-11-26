"""趋势环境度量：日线均线/斜率、区间位置与已完成周线趋势。

职责边界：纯计算；不取数、不评分、不写库。周线趋势直接复用
``QAIndicator.vpa.features.higher_timeframe_context``，避免出现第二套
“周线聚合”实现。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, Sequence

import numpy as np
import pandas as pd

from QUANTAXIS.QAIndicator.vpa.features import higher_timeframe_context

__all__ = ["TrendContext", "build_trend_context"]


class TrendParameters(Protocol):
    position_lookback: int
    weekly_ma_period: int


@dataclass(frozen=True)
class TrendContext:
    """一次分析的趋势环境；缺失项保持 ``None``。"""

    close: float
    ma20: Optional[float]
    ma60: Optional[float]
    ma120: Optional[float]
    slope20: Optional[float]
    lookback_high: Optional[float]
    lookback_low: Optional[float]
    position_ratio: Optional[float]
    weekly_status: str
    weekly_trend: Optional[str]
    weekly_weeks: int


def _ma(values: Sequence[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    window = values[-period:]
    if any(not np.isfinite(value) for value in window):
        return None
    return sum(window) / period


def _slope(values: Sequence[float], lookback: int = 5) -> Optional[float]:
    if len(values) < lookback + 1:
        return None
    base = values[-lookback - 1]
    if not np.isfinite(base) or base == 0:
        return None
    return values[-1] / base - 1


def build_trend_context(features: pd.DataFrame, parameters: TrendParameters) -> TrendContext:
    """从逐根特征计算趋势环境；周线不足时记 ``weekly_status="missing"``。"""
    if features.empty or "close" not in features.columns:
        raise ValueError("趋势环境需要非空的 close 列")
    closes = [float(value) for value in features["close"]]
    if not np.isfinite(closes[-1]):
        raise ValueError("最新收盘价不是有限值")

    lookback = int(parameters.position_lookback)
    highs = [float(value) for value in features["high"]][-lookback:]
    lows = [float(value) for value in features["low"]][-lookback:]
    high = max(highs) if highs else None
    low = min(lows) if lows else None
    position = None
    if high is not None and low is not None and high > low:
        position = (closes[-1] - low) / (high - low)

    weekly_status, weekly_trend, weeks = "missing", None, 0
    try:
        weekly = higher_timeframe_context(features)
    except (ValueError, KeyError):
        weekly = {"status": "unavailable"}
    if weekly.get("status") == "available":
        weekly_status = "available"
        weekly_trend = str(weekly.get("trend"))
        weeks = int(weekly.get("weeks") or 0)

    return TrendContext(
        close=closes[-1],
        ma20=_ma(closes, 20),
        ma60=_ma(closes, 60),
        ma120=_ma(closes, 120),
        slope20=_slope(closes, 5),
        lookback_high=high,
        lookback_low=low,
        position_ratio=position,
        weekly_status=weekly_status,
        weekly_trend=weekly_trend,
        weekly_weeks=weeks,
    )
