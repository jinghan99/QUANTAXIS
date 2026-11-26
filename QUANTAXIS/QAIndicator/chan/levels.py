"""级别映射（P4-02）。

固定级别序列，提供相邻级别查询。约定：**向上聚合安全，向下拆分禁止**。
"""
from __future__ import annotations

from typing import List, Optional

__all__ = ["LEVELS", "level_rank", "finer_level", "coarser_level", "is_finer"]

LEVELS: List[str] = ["1m", "5m", "15m", "30m", "60m", "D", "W", "M"]


def level_rank(level: str) -> int:
    try:
        return LEVELS.index(level)
    except ValueError as exc:
        raise ValueError(f"未定义级别：{level}") from exc


def finer_level(level: str) -> Optional[str]:
    """返回次级别（更细一级）；已是最小级别返回 ``None``。"""
    rank = level_rank(level)
    return LEVELS[rank - 1] if rank > 0 else None


def coarser_level(level: str) -> Optional[str]:
    rank = level_rank(level)
    return LEVELS[rank + 1] if rank + 1 < len(LEVELS) else None


def is_finer(a: str, b: str) -> bool:
    """``a`` 是否比 ``b`` 更细。"""
    return level_rank(a) < level_rank(b)
