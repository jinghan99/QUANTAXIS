"""Versioned parameters for the market trend ranking boards."""
from __future__ import annotations

from QUANTAXIS.QAIndicator.trend.params import TrendProfile

__all__ = ["TrendProfile"]

LONG_60 = TrendProfile(
    board_kind="long_60",
    label="中期趋势榜",
    window=60,
    min_valid=54,
    min_bars=65,
    ma_periods=(5, 10, 20, 60),
    suspension_window=60,
    suspension_limit=6,
    one_word_window=60,
    one_word_limit=3,
    er_high=0.35,
)

LAUNCH_20 = TrendProfile(
    board_kind="launch_20",
    label="趋势启动榜",
    window=20,
    min_valid=18,
    min_bars=25,
    ma_periods=(5, 10, 20),
    suspension_window=20,
    suspension_limit=2,
    one_word_window=20,
    one_word_limit=2,
    er_high=0.50,
)

PROFILES = {
    LONG_60.board_kind: LONG_60,
    LAUNCH_20.board_kind: LAUNCH_20,
}
PROFILE_ORDER = ("long_60", "launch_20")
POOLS = ("main", "bj")
