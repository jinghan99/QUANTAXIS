"""笔级量价聚合：把 VPA 逐根特征汇总成“上涨段 / 回调段”的质量度量。

职责边界（``AGENTS.md`` 第 4.1 节）：只做**纯计算**，输入是缠论笔与已算好的
逐根特征，输出不可变度量；不取数、不判定买卖点、不评分、不写库。

为什么需要这一层
----------------
VPA 的事件规则是逐根/多根的，而需求里的“回调缩量”“跌幅收窄”“实体收缩”
是**段落级**语义。直接用单根阈值会把“某天缩量”当成“回调健康”。本模块按
笔的起止日期切片，用段内均值/中位数表达段级事实，缺失值保持 ``None``，
由评分层记为 ``missing`` 而不是补默认值。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

__all__ = ["LegProfile", "LegUnavailable", "build_leg_profile"]


class LegUnavailable(ValueError):
    """笔的区间无法映射到特征序列；调用方必须显式降级。"""

    status = "unavailable"


@dataclass(frozen=True)
class LegProfile:
    """一段（笔）的价格与量能度量；全部为原始单位（价格 CNY、量股）。"""

    direction: int
    start_date: date
    end_date: date
    bar_count: int
    high: float
    low: float
    price_change: float
    return_pct: float
    volume_mean: Optional[float]
    volume_median: Optional[float]
    relative_volume_mean: Optional[float]
    relative_volume_median: Optional[float]
    body_median: Optional[float]
    body_shrink_ratio: Optional[float]
    spread_mean: Optional[float]
    close_location_mean: Optional[float]
    lower_wick_max: Optional[float]
    upper_wick_max: Optional[float]
    atr_mean: Optional[float] = None


def _finite_mean(values: Sequence[float]) -> Optional[float]:
    usable = [float(value) for value in values if value is not None and np.isfinite(value)]
    return sum(usable) / len(usable) if usable else None


def _finite_median(values: Sequence[float]) -> Optional[float]:
    usable = [float(value) for value in values if value is not None and np.isfinite(value)]
    return float(np.median(usable)) if usable else None


def _finite_max(values: Sequence[float]) -> Optional[float]:
    usable = [float(value) for value in values if value is not None and np.isfinite(value)]
    return max(usable) if usable else None


def _column(frame: pd.DataFrame, name: str) -> list[float]:
    if name not in frame.columns:
        return []
    return [float(value) if pd.notna(value) else np.nan for value in frame[name]]


def build_leg_profile(
    bi: Any,
    features: pd.DataFrame,
    index_by_date: Mapping[date, int],
) -> LegProfile:
    """按笔的起止日期切片特征，计算段级度量。

    ``features`` 必须包含 ``date/open/high/low/close/volume/body/spread``
    与 VPA 特征列；缺失列按 ``None`` 处理，不伪造数值。
    """
    start_day = bi.sdt.date()
    end_day = bi.edt.date()
    start_index = index_by_date.get(start_day)
    end_index = index_by_date.get(end_day)
    if start_index is None or end_index is None:
        raise LegUnavailable(f"笔 {start_day}~{end_day} 的端点不在特征序列中")
    if end_index < start_index:
        raise LegUnavailable(f"笔 {start_day}~{end_day} 的端点顺序反转")

    rows = features.iloc[start_index:end_index + 1]
    if rows.empty:
        raise LegUnavailable(f"笔 {start_day}~{end_day} 无可用特征行")

    bodies = _column(rows, "body")
    shrink: Optional[float] = None
    if len(bodies) >= 4:
        half = len(bodies) // 2
        first, second = _finite_median(bodies[:half]), _finite_median(bodies[half:])
        if first is not None and second is not None and first > 0:
            shrink = second / first

    high = float(bi.high)
    low = float(bi.low)
    start_price = float(bi.start_price)
    close_price = float(bi.end_price)
    change = close_price - start_price
    return LegProfile(
        direction=int(bi.direction),
        start_date=start_day,
        end_date=end_day,
        bar_count=int(len(rows)),
        high=high,
        low=low,
        price_change=change,
        return_pct=(change / start_price) if start_price else 0.0,
        volume_mean=_finite_mean(_column(rows, "volume")),
        volume_median=_finite_median(_column(rows, "volume")),
        relative_volume_mean=_finite_mean(_column(rows, "relative_volume")),
        relative_volume_median=_finite_median(_column(rows, "relative_volume")),
        body_median=_finite_median(bodies),
        body_shrink_ratio=shrink,
        spread_mean=_finite_mean(_column(rows, "spread")),
        close_location_mean=_finite_mean(_column(rows, "close_location")),
        lower_wick_max=_finite_max(_column(rows, "lower_wick_fraction")),
        upper_wick_max=_finite_max(_column(rows, "upper_wick_fraction")),
        atr_mean=_finite_mean(_column(rows, "atr")),
    )
