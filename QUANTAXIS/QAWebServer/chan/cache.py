"""有界 TTL 缓存（Wave 0.4 / Wave 6）。

三个扫描器（rank/hot/replay）共用同一实现：命中刷新 LRU 顺序、超过
``max_entries`` 淘汰最久未用；``ttl<=0`` 视为不缓存。
"""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any, Tuple

__all__ = ["BoundedCache", "DEFAULT_MAX_ENTRIES"]

DEFAULT_MAX_ENTRIES = 128


class BoundedCache:
    """``key -> (stored_at, payload)``，带 TTL 与容量上限。"""

    def __init__(self, ttl: int = 900, max_entries: int = DEFAULT_MAX_ENTRIES):
        self.ttl = ttl
        self.max_entries = max(1, int(max_entries))
        self._data: "OrderedDict[Tuple, Tuple[float, Any]]" = OrderedDict()

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key: Tuple, now: float | None = None):
        """命中返回 payload（并刷新 LRU），否则 ``None``。"""
        if self.ttl <= 0:
            return None  # ttl=0 表示不缓存（与原实现一致）
        stamp = time.time() if now is None else now
        entry = self._data.get(key)
        if entry is None:
            return None
        if stamp - entry[0] > self.ttl:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return entry[1]

    def set(self, key: Tuple, payload: Any, now: float | None = None) -> None:
        stamp = time.time() if now is None else now
        self._data[key] = (stamp, payload)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

    def keys(self):
        return list(self._data)
