"""日线聚合为周线（只做向上聚合，不向下拆分）。

对应：区间套需要“更高级别”数据，向上聚合是安全且可验证的操作；
向下拆分（如把日线拆成小时线）会生成虚构数据，禁止使用。
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Sequence

from ...QAIndicator.chan.bars import RawBar

__all__ = ["resample_weekly", "resample_monthly"]


def resample_weekly(bars: Sequence[RawBar]) -> List[RawBar]:
    """按 ISO 周聚合为周线。输入需按时间升序。"""
    if not bars:
        return []

    groups: List[List[RawBar]] = []
    keys: List[tuple] = []
    for bar in bars:
        iso = bar.dt.isocalendar()
        key = (iso.year, iso.week)
        if not keys or keys[-1] != key:
            keys.append(key)
            groups.append([bar])
        else:
            groups[-1].append(bar)

    out: List[RawBar] = []
    for i, group in enumerate(groups):
        out.append(
            RawBar(
                symbol=group[0].symbol,
                dt=group[-1].dt,
                open=group[0].open,
                high=max(b.high for b in group),
                low=min(b.low for b in group),
                close=group[-1].close,
                vol=sum(b.vol for b in group),
                amount=sum(b.amount for b in group),
                freq="W",
                idx=i,
            )
        )
    return out


def resample_monthly(bars: Sequence[RawBar]) -> List[RawBar]:
    """按自然月聚合为月线（同样只做向上聚合）。"""
    if not bars:
        return []

    groups: List[List[RawBar]] = []
    keys: List[tuple] = []
    for bar in bars:
        key = (bar.dt.year, bar.dt.month)
        if not keys or keys[-1] != key:
            keys.append(key)
            groups.append([bar])
        else:
            groups[-1].append(bar)

    out: List[RawBar] = []
    for i, group in enumerate(groups):
        out.append(
            RawBar(
                symbol=group[0].symbol,
                dt=group[-1].dt,
                open=group[0].open,
                high=max(b.high for b in group),
                low=min(b.low for b in group),
                close=group[-1].close,
                vol=sum(b.vol for b in group),
                amount=sum(b.amount for b in group),
                freq="M",
                idx=i,
            )
        )
    return out
