"""``/chan/rank`` 的接口适配层（Wave 6：扫描编排已迁至 ``QAStrategy/chan/scan.py``）。

本模块只负责：
- 由参数组装 ``ChanParams`` 并计算缓存键（含 ``as_of``）；
- TTL + LRU 缓存与 single-flight（并发同一键只算一次）；
- ``warming`` 语义：计算未完成时不返回空表；
- 把编排结果原样透出（字段契约保持不变）。

扫描、池化、打分、分档等策略逻辑在 ``QAStrategy/chan/scan.py``。
"""
from __future__ import annotations

import threading
import time
from typing import Dict, Optional, Tuple

from .cache import DEFAULT_MAX_ENTRIES, BoundedCache
from .scan_cache import ScanDiskCache
from ...QAIndicator.chan.engine import ChanEngine
from ...QAIndicator.chan.params import ChanParams
from ...QAFetch.chan.loader import DailyBarLoader
from ...QAStrategy.chan.board import DEFAULT_BUY_MIN, DEFAULT_WATCH_MIN
from ...QAStrategy.chan.board import V2_BUY_SCORE, V2_WATCH_SCORE
from ...QAStrategy.chan.scan import (
    BUY_TYPES,
    DEFAULT_HORIZON,
    DEFAULT_MAX_BUY,
    DEFAULT_WINDOW,
    HORIZONS,
    SignalScanner,
)

__all__ = [
    "RankScanner",
    "DEFAULT_HORIZON",
    "DEFAULT_WINDOW",
    "MAX_LIMIT",
    "DEFAULT_MAX_BUY",
    "BUY_TYPES",
    "HORIZONS",
    "score_model",
]

MAX_LIMIT = 100
MAX_HORIZON = 20
DEFAULT_TTL = 900


def score_model() -> str:
    """评分口径：``legacy``（四项加权，默认）或 ``eb``（经验贝叶斯）。"""
    import os

    mode = os.environ.get("QA_SCORE_MODEL", "legacy").strip().lower()
    return mode if mode in ("legacy", "eb") else "legacy"


class RankScanner:
    def __init__(
        self,
        ttl: int = DEFAULT_TTL,
        wait_seconds: float = 3.0,
        loader_factory=DailyBarLoader,
        lookback_days: int = 730,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        as_of_ttl: int = 60,
        engine_factory=None,
        scan_cache_dir=None,
        use_disk_cache: bool = True,
        score_version: str = "v2.0",
    ):
        self.ttl = ttl
        self.wait_seconds = wait_seconds
        self._loader_factory = loader_factory
        self.lookback_days = lookback_days
        self._lock = threading.Lock()
        self._cache = BoundedCache(ttl=ttl, max_entries=max_entries)
        self._last_pooled: dict | None = None
        self._inflight: Dict[Tuple, threading.Event] = {}
        self._as_of_ttl = as_of_ttl
        self._as_of_cache: Optional[Tuple[float, str]] = None
        self._active_key: Optional[str] = None
        self._disk = ScanDiskCache(scan_cache_dir)
        self._use_disk = use_disk_cache
        self._score_version = score_version
        self._scanner = SignalScanner(
            loader_factory=loader_factory,
            engine_factory=engine_factory or (lambda params: ChanEngine(params)),
            lookback_days=lookback_days,
        )

    # ------------------------------------------------------------------
    def _as_of_value(self) -> Optional[str]:
        """最后完整交易日；短缓存 60 秒，避免每次请求都查库。"""
        now = time.time()
        if self._as_of_cache and now - self._as_of_cache[0] <= self._as_of_ttl:
            return self._as_of_cache[1]
        loader = self._loader_factory()
        try:
            value = loader.latest_complete_trade_date()
        except Exception:  # noqa: BLE001 - 读不到就不当作缓存键，让 _scan 报 failed
            return None
        finally:
            try:
                loader.close()
            except Exception:  # noqa: BLE001
                pass
        if value:
            self._as_of_cache = (now, value)
        return value

    def _key(self, horizon, window, basis, universe_limit, params, as_of):
        return (
            self._score_version, as_of, horizon, window, basis, universe_limit,
            params.params_hash(), V2_BUY_SCORE, V2_WATCH_SCORE, DEFAULT_MAX_BUY,
        )

    def peek(self, horizon: int = DEFAULT_HORIZON, window: int = DEFAULT_WINDOW,
             basis: str = "bi", universe_limit: Optional[int] = None):
        """只查内存/落盘缓存，**不触发扫描**；命中返回 ``(payload, state)``。

        扫描执行器只有 1 个 worker，长时间全市场扫描会阻塞队列；缓存命中必须
        走这条快路径，否则磁盘缓存等于没用。
        """
        params = ChanParams(zs_basis=basis)
        as_of = self._as_of_value()
        key = self._key(horizon, window, basis, universe_limit, params, as_of)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached, "hit"
        if not self._use_disk:
            return None, None
        stored = self._disk.get(key, as_of)
        if stored is None:
            return None, None
        with self._lock:
            self._cache.set(key, stored)
        return stored, "disk"

    # ------------------------------------------------------------------
    def get(
        self,
        horizon: int = DEFAULT_HORIZON,
        window: int = DEFAULT_WINDOW,
        basis: str = "bi",
        universe_limit: Optional[int] = None,
        limit: int = 10,
        offset: int = 0,
        buy_min: float = DEFAULT_BUY_MIN,
        watch_min: float = DEFAULT_WATCH_MIN,
    ) -> Tuple[Optional[dict], str]:
        params = ChanParams(zs_basis=basis)
        as_of = self._as_of_value()
        key = self._key(horizon, window, basis, universe_limit, params, as_of)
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
            if self._use_disk:
                stored = self._disk.get(key, as_of)
                if stored is not None:
                    with self._lock:
                        self._cache.set(key, stored)
                    return stored, "disk"
            return None, "warming"
        if self._use_disk:
            stored = self._disk.get(key, as_of)
            if stored is not None:
                with self._lock:
                    self._cache.set(key, stored)
                return stored, "disk"
        started = time.time()
        try:
            payload = self._scan(horizon, window, basis, params, universe_limit, started,
                                 buy_min, watch_min, as_of=as_of)
            if payload.get("status") in ("available", "degraded"):
                with self._lock:
                    self._cache.set(key, payload)
                if self._use_disk and as_of:
                    self._disk.set(key, as_of, payload)
            return payload, "miss"
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            event.set()

    # ------------------------------------------------------------------
    def _scan(self, horizon, window, basis, params, universe_limit, started,
              buy_min=DEFAULT_BUY_MIN, watch_min=DEFAULT_WATCH_MIN,
              as_of: Optional[str] = None,
              buy_score: float = 75.0, watch_score: float = 50.0) -> dict:
        progress_key = f"{as_of}:{horizon}:{window}:{basis}:{universe_limit}"
        self._active_key = progress_key
        payload, pooled = self._scanner.scan(
            horizon=horizon,
            window=window,
            basis=basis,
            params=params,
            universe_limit=universe_limit,
            started=started,
            as_of=as_of,
            max_buy=DEFAULT_MAX_BUY,
            buy_score=buy_score,
            watch_score=watch_score,
            progress_key=progress_key,
        )
        if pooled:
            with self._lock:
                self._last_pooled = pooled
        return payload

    # ------------------------------------------------------------------
    def pooled(self) -> dict | None:
        """最近一次扫描的池化统计（供详情页“池化对照”使用）。"""
        with self._lock:
            return self._last_pooled

    def warming_payload(self) -> dict:
        tracker = getattr(self._scanner, "_progress", {}) or {}
        progress = dict(tracker.get(self._active_key) or {}) if self._active_key else {}
        total = int(progress.get("total") or 0)
        done = int(progress.get("done") or 0)
        return {
            "status": "warming",
            "meta": {
                "as_of": progress.get("as_of"),
                "horizon": DEFAULT_HORIZON, "window": DEFAULT_WINDOW,
                "universe": total, "covered": done, "failed": 0, "candidates": 0,
                "corpus_signals": 0, "elapsed_ms": 0,
                "progress": {"done": done, "total": total},
                "notes": ["全市场扫描进行中，稍后重试（结果会缓存）"],
            },
            "items": [],
        }
