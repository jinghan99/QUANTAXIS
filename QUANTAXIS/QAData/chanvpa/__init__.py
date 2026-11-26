"""ChanVPA 数据适配（只有形态与一致性校验，不取数、不计算结构）。"""
from __future__ import annotations

from .bars import (
    ChanVpaBarsError,
    REQUIRED_COLUMNS,
    assert_series_match,
    frame_fingerprint,
    normalize_security_id,
    slice_as_of,
    to_raw_bars,
)

__all__ = [
    "REQUIRED_COLUMNS",
    "ChanVpaBarsError",
    "to_raw_bars",
    "slice_as_of",
    "assert_series_match",
    "frame_fingerprint",
    "normalize_security_id",
]
