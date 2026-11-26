"""ChanVPA 策略层：运行上下文、VPA 事件适配、B2 单股编排。"""
from __future__ import annotations

from .contracts import (
    STATUS_LABELS,
    STATUSES,
    STRATEGY_ID,
    ChanVpaRunContext,
    make_context,
)
from .insight import (
    build_alerts,
    build_backtest,
    build_events,
    build_insight,
    build_probabilities,
    build_recommendation,
    build_vpa_events,
)
from .strategy import ChanVpaAnalysis, ChanVpaStrategy, locate_b2_legs
from .vpa_events import build_observations

__all__ = [
    "STATUSES",
    "STATUS_LABELS",
    "STRATEGY_ID",
    "ChanVpaRunContext",
    "make_context",
    "ChanVpaAnalysis",
    "ChanVpaStrategy",
    "locate_b2_legs",
    "build_observations",
    "build_insight",
    "build_events",
    "build_alerts",
    "build_backtest",
    "build_probabilities",
    "build_recommendation",
    "build_vpa_events",
]
