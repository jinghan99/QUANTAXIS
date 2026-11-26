"""逐 bar 流式确认簿：保留“曾经确认过”的缠论买卖点。

问题：``ChanEngine.analyze`` 只给出 ``as_of`` 最终结构下的信号；后续 K 线可能让
一个**已确认**信号从最终结构中消失（已实测 B2 消失）。这会让榜单、评分和
后续概率每日漂移。

做法：按时间顺序增量喂 bar，收集每个中间时点 ``dt_confirm`` 已出现的信号，
按 ``uid`` 去重后合并回最终结果。只做计算，不写库。
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional, Sequence

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
from QUANTAXIS.QAIndicator.chan.params import ChanParams

__all__ = ["collect_ever_confirmed", "merge_ever_confirmed"]


def collect_ever_confirmed(
    bars: Sequence[Any],
    *,
    params: Optional[ChanParams] = None,
    as_of: Optional[date] = None,
) -> list[Any]:
    """返回窗口内“曾经确认”的买卖点（按 uid 去重，保留最后出现的实例）。"""
    if not bars:
        return []
    engine = ChanEngine(params or ChanParams())
    seen: dict[str, Any] = {}
    for bar in bars:
        try:
            result = engine.update_bar(bar)
        except ValueError:
            break
        for signal in result.signals:
            confirmed = getattr(signal, "dt_confirm", None)
            if confirmed is None:
                continue
            if as_of is not None and confirmed.date() > as_of:
                continue
            seen[getattr(signal, "uid", "")] = signal
    return sorted(seen.values(), key=lambda item: (item.dt_confirm, item.dt))


def merge_ever_confirmed(result: Any, extra: Sequence[Any]) -> int:
    """把流式信号合并进 ``ChanResult.signals``；返回新增数量。"""
    existing = {getattr(signal, "uid", "") for signal in getattr(result, "signals", [])}
    added = [signal for signal in extra if getattr(signal, "uid", "") not in existing]
    if not added:
        return 0
    combined = list(getattr(result, "signals", [])) + added
    combined.sort(key=lambda item: (item.dt_confirm or item.dt, item.type))
    result.signals = combined
    return len(added)
