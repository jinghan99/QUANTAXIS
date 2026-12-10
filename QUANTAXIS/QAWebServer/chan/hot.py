"""缠论信号榜服务（``GET /chan/hot``）。

职责：服务端解析 scope（近 N 日日均成交额 Top ``limit``）→ 读取日线 →
调用结构引擎 → 按 ``QAStrategy.chan.ranking`` 排序。**不在 Handler 里做数据访问**。

为什么不是"按查看次数"的热门
------------------------------
VPA 的 hot 是"用户活动"榜；缠论需要的是"结构上刚出现买点"的榜。
两者口径不同，因此单独建榜，并在 ``meta.scope`` 里写明口径，避免混淆。

性能与降级
----------
- 计算在受控线程池中执行（Handler 用 ``run_in_executor``），不阻塞 IOLoop；
- 结果按 ``(as_of, limit, window, basis, params_hash)`` 缓存 ``ttl`` 秒；
- 同一 key 并发只算一次（single-flight）；
- 计算超时返回 ``warming``，不返回空表冒充"没有信号"。
"""
from __future__ import annotations

import threading
import time
from datetime import date as _date
from datetime import timedelta
from typing import Dict, List, Optional, Tuple

from pymongo.errors import PyMongoError

from .cache import DEFAULT_MAX_ENTRIES, BoundedCache
from ...QAIndicator.chan.engine import ChanEngine
from ...QAIndicator.chan.params import ChanParams
from ...QAFetch.chan.loader import DailyBarLoader
__all__ = ["HotScanner", "DEFAULT_LIMIT", "MAX_LIMIT", "MAX_WINDOW", "LOOKBACK_DAYS"]

DEFAULT_LIMIT = 120
MAX_LIMIT = 300
DEFAULT_WINDOW = 10
MAX_WINDOW = 60
LOOKBACK_DAYS = 500
DEFAULT_TTL = 900
SCHEMA_VERSION = 1
#: 批量读前复权在冷缓存下会超过 20s；这里给榜单扫描留够预算，
#: 超时按 warming 返回（Handler 202），不把可重试的慢查询说成失败。
DEFAULT_LOADER_TIMEOUT_MS = 60_000


class HotScanner:
    def __init__(
        self,
        ttl: int = DEFAULT_TTL,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        lookback_days: int = LOOKBACK_DAYS,
        loader_factory=None,
        adjust: str = "qfq",
        loader_timeout_ms: int = DEFAULT_LOADER_TIMEOUT_MS,
    ):
        self.ttl = ttl
        self.lookback_days = lookback_days
        self.adjust = adjust
        self._loader_timeout_ms = int(loader_timeout_ms)
        self._loader_factory = loader_factory or (
            lambda: DailyBarLoader(timeout_ms=self._loader_timeout_ms))
        self._lock = threading.Lock()
        self._cache = BoundedCache(ttl=ttl, max_entries=max_entries)
        self._inflight: Dict[Tuple, threading.Event] = {}

    # ------------------------------------------------------------------
    def get(
        self,
        limit: int = DEFAULT_LIMIT,
        window: int = DEFAULT_WINDOW,
        basis: str = "bi",
        wait_seconds: float = 3.0,
    ) -> Tuple[dict, str]:
        """返回 ``(payload, cache_state)``；``cache_state`` ∈ hit/miss/warming。"""
        params = ChanParams(zs_basis=basis)
        key = (limit, window, basis, params.params_hash())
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
            event.wait(timeout=wait_seconds)
            with self._lock:
                cached = self._cache.get(key)
            if cached is not None:
                return cached, "hit"
            return self._warming(limit, window, basis, params), "warming"

        started = time.time()
        try:
            payload = self._scan(limit, window, basis, params, started)
            # 失败/空不写缓存，避免把一次错误固定成 15 分钟的“正常空表”
            if payload.get("status") in ("available", "degraded"):
                with self._lock:
                    self._cache.set(key, payload)
            return payload, "miss"
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            event.set()

    # ------------------------------------------------------------------
    def _scan(
        self, limit: int, window: int, basis: str, params: ChanParams, started: float
    ) -> dict:
        from ...QAStrategy.chan.ranking import rank_signals

        loader = self._loader_factory()
        failures: List[str] = []
        results = {}
        names: Dict[str, str] = {}
        universe: List[dict] = []
        as_of: Optional[str] = None
        try:
            try:
                universe = loader.top_by_turnover(days=20, limit=limit)
            except PyMongoError:
                # 成交额排行查询超时属于可重试的中间态：返回 warming（Handler 202），
                # 由缓存 TTL 失效前的下一次请求重算，不返回 503 让前端显示错误。
                return self._warming(limit, window, basis, params)
            if not universe:
                return self._unavailable("成交额排行无标的（stock_day 是否为空？）", limit, window, basis, params)
            as_of = str(universe[0]["last_date"])
            end = as_of
            start = (
                _date.fromisoformat(as_of) - timedelta(days=self.lookback_days)
            ).isoformat()
            engine = ChanEngine(params)
            names.update({row["security_id"]: row.get("name") or "" for row in universe})
            try:
                batch = loader.load_batch(
                    [(row["market"], row["code"]) for row in universe], start, end,
                    adjust=self.adjust,
                )
            except Exception as exc:  # noqa: BLE001 - 记录类型，不吞来源
                failures.append(f"batch: {type(exc).__name__}")
                batch = {}
            for row in universe:
                symbol = row["security_id"]
                bars = batch.get(symbol)
                if not bars:
                    failures.append(f"{symbol}: {start}~{end} 无日线")
                    continue
                if len(bars) < 60:
                    failures.append(f"{symbol}: 仅 {len(bars)} 根 bar（<60）")
                    continue
                try:
                    results[symbol] = engine.analyze(bars, symbol=symbol, freq="D")
                except Exception as exc:  # noqa: BLE001 - 记录类型，不吞来源
                    failures.append(f"{symbol}: {type(exc).__name__}")
        finally:
            loader.close()

        items = rank_signals(results, window=window, limit=limit)
        for item in items:
            item["name"] = names.get(item["security_id"], "")
        covered = len(results)
        state = "available" if covered else "unavailable"
        if covered and failures and len(failures) > covered * 0.2:
            state = "degraded"
        payload = {
            "status": state,
            "meta": {
                "schema_version": SCHEMA_VERSION,
                "as_of": as_of,
                "state": state,
                "scope": {
                    "kind": "turnover",
                    "days": 20,
                    "requested": limit,
                    "resolved": len(universe),
                    "bias": "股票池取当前 stock_list，含幸存者偏差，非 PIT",
                },
                "covered": covered,
                "failed": len(failures),
                "failures": failures[:20],
                "window": window,
                "basis": basis,
                "params_hash": params.params_hash(),
                "elapsed_ms": int((time.time() - started) * 1000),
                "notes": [
                    "信号榜单只统计最近 window 根 bar 内 dt_confirm 的买点（B1/B2/B3）",
                    "日线前复权（canonical QFQ），不是研究结论或推荐；失效/过期信号不计入榜单",
                ],
            },
            "items": items,
        }
        return payload

    # ------------------------------------------------------------------
    def warming_payload(
        self, limit: int = DEFAULT_LIMIT, window: int = DEFAULT_WINDOW, basis: str = "bi"
    ) -> dict:
        """未完成计算时的显式状态（不得用空表冒充"无信号"）。"""
        return self._warming(limit, window, basis, ChanParams(zs_basis=basis))

    def _warming(self, limit: int, window: int, basis: str, params: ChanParams) -> dict:
        return {
            "status": "warming",
            "meta": {
                "schema_version": SCHEMA_VERSION,
                "as_of": None,
                "state": "warming",
                "scope": {"kind": "turnover", "days": 20, "requested": limit, "resolved": 0},
                "covered": 0,
                "failed": 0,
                "window": window,
                "basis": basis,
                "params_hash": params.params_hash(),
                "elapsed_ms": 0,
                "notes": ["首次计算尚未完成，请稍后重试（结果会缓存）"],
            },
            "items": [],
        }

    def _unavailable(
        self, reason: str, limit: int, window: int, basis: str, params: ChanParams
    ) -> dict:
        return {
            "status": "unavailable",
            "meta": {
                "schema_version": SCHEMA_VERSION,
                "as_of": None,
                "state": "unavailable",
                "scope": {"kind": "turnover", "days": 20, "requested": limit, "resolved": 0},
                "covered": 0,
                "failed": 0,
                "window": window,
                "basis": basis,
                "params_hash": params.params_hash(),
                "elapsed_ms": 0,
                "notes": [reason],
            },
            "items": [],
        }

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
