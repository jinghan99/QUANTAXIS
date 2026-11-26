"""ChanVPA 指标层：参数契约、笔级量价聚合、趋势环境、B2 评分。

`legs/context/scoring` 均为纯计算；不含取数、结构与数据库访问。
"""
from __future__ import annotations

from .context import TrendContext, build_trend_context
from .legs import LegProfile, LegUnavailable, build_leg_profile
from .params import (
    B1_SUB_ITEMS,
    B2_SUB_ITEMS,
    B3_SUB_ITEMS,
    ChanVpaParams,
    DEFAULT_PATH,
)
from .scoring import (
    ABSORPTION_KINDS,
    B2Inputs,
    DEMAND_KINDS,
    SUPPLY_KINDS,
    VpaObservation,
    bar_demand,
    bar_supply,
    build_b2_signal,
    score_b2,
)

__all__ = [
    "ChanVpaParams",
    "DEFAULT_PATH",
    "B1_SUB_ITEMS",
    "B2_SUB_ITEMS",
    "B3_SUB_ITEMS",
    "LegProfile",
    "LegUnavailable",
    "build_leg_profile",
    "TrendContext",
    "build_trend_context",
    "VpaObservation",
    "B2Inputs",
    "DEMAND_KINDS",
    "SUPPLY_KINDS",
    "ABSORPTION_KINDS",
    "bar_demand",
    "bar_supply",
    "score_b2",
    "build_b2_signal",
]
