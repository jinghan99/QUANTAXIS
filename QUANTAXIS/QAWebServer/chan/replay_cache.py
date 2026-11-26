"""R4：``/chan/replay`` 的内存缓存与 warming 状态。

口径
----
- 缓存键：``symbol + window + end + history_start + basis + params_hash``；
- TTL 默认 15 分钟；同一键并发只算一次（single-flight）；
- 等待超时返回 ``warming`` 状态，**不返回空表冒充“没有回放”**；
- 纯内存、进程内；重启后首次请求重新计算（属于预期行为）。
"""
from __future__ import annotations

from .cache import DEFAULT_MAX_ENTRIES, BoundedCache

import threading
import time
from typing import Callable, Dict, Tuple

__all__ = ["ReplayCache", "DEFAULT_TTL", "DEFAULT_WAIT"]

DEFAULT_TTL = 900
DEFAULT_WAIT = 2.0


class ReplayCache:
    def __init__(self, ttl: int = DEFAULT_TTL, wait_seconds: float = DEFAULT_WAIT,
                 max_entries: int = DEFAULT_MAX_ENTRIES):
        self.ttl = ttl
        self.wait_seconds = wait_seconds
        self._lock = threading.Lock()
        self._cache = BoundedCache(ttl=ttl, max_entries=max_entries)
        self._inflight: Dict[Tuple, threading.Event] = {}

    def get(self, key: Tuple, compute: Callable[[], dict]):
        """返回 ``(payload, cache_state)``；``cache_state`` ∈ hit/miss/warming。"""
        now = time.time()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached, "hit"
            event = self._inflight.get(key)
            owner = event is None
            if owner:
                event = threading.Event()
                self._inflight[key] = event

        if not owner:
            event.wait(timeout=self.wait_seconds)
            with self._lock:
                cached = self._cache.get(key)
            if cached is not None:
                return cached, "hit"
            return None, "warming"

        try:
            payload = compute()
            with self._lock:
                self._cache.set(key, payload)
            return payload, "miss"
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            event.set()

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def warming_payload(self) -> dict:
        return {
            "status": "warming",
            "meta": {
                "symbol": None,
                "window": 0,
                "start": None,
                "end": None,
                "bars": 0,
                "cache": "warming",
                "pit": "每个 step 以 as_of 截断重算，禁止前端切片冒充回放",
                "note": "回放快照正在计算，稍后重试（结果会缓存）",
            },
            "events": [],
            "steps": [],
        }
