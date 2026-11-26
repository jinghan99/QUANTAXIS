"""VPA 事件中文标签（图表标记与事件明细共用，避免两套映射）。"""
from __future__ import annotations

from typing import Any, Iterable

__all__ = ["VPA_LABELS", "INACTIVE_STATUSES", "select_vpa_events"]

#: 只展示这些量价事件，避免几百条噪声。
VPA_LABELS: dict[str, tuple[str, str]] = {
    "upward_price_volume_confirmation": ("需求", "up"),
    "downward_price_volume_confirmation": ("供应", "down"),
    "absorption_strength": ("承接", "up"),
    "stopping_volume_bullish_candidate": ("止跌", "up"),
    "stopping_volume_bearish_candidate": ("止涨", "down"),
    "downtrend_climax_candidate": ("低位高潮", "up"),
    "uptrend_climax_candidate": ("高位高潮", "down"),
    "distribution_warning": ("派发警示", "down"),
    "supply_test": ("供应测试", "up"),
    "demand_test": ("需求测试", "down"),
}
INACTIVE_STATUSES = frozenset({"failed", "expired"})


def select_vpa_events(observations: Iterable[Any], *, limit: int) -> tuple[list[dict[str, Any]], bool]:
    """按日期倒序取最近的已识别量价事件，返回 ``(rows, truncated)``。"""
    seen: set[tuple[int, str]] = set()
    rows: list[dict[str, Any]] = []
    for item in observations:
        label = VPA_LABELS.get(item.kind)
        if label is None or item.status in INACTIVE_STATUSES:
            continue
        key = (item.index, item.kind)
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "date": item.observed_on.isoformat(),
            "index": item.index,
            "kind": item.kind,
            "label": label[0],
            "tone": label[1],
            "direction": item.direction,
            "status": item.status,
        })
    rows.sort(key=lambda row: (row["date"], row["kind"]), reverse=True)
    truncated = len(rows) > limit
    return rows[:limit], truncated
