"""全市场信号扫描编排（Wave 6：从 ``QAWebServer/chan/rank.py`` 迁出）。

职责
----
- 读取「最后完整交易日」的股票池与近 ``lookback_days`` 日线；
- 逐标的做结构分析，收集**已确认**买点的结构桶与各 horizon 未来收益；
- 用池化概率给候选打分并分档（``board.assign_boards``）；
- 返回 ``(payload, pooled_by_horizon)``，由调用方决定缓存与 HTTP 语义。

本模块不处理 HTTP、不写缓存、不返回 warming：缓存键、single-flight 与
``warming`` 属于接口层职责（``QAWebServer/chan/rank.py``）。
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Tuple

from ...QAFetch.chan.loader import DailyBarLoader
from .board import assign_boards_v2, pooled_probability, resolve_probability
from .score_v2 import (
    attach_minute,
    build_metrics,
    detect_trend_continuation,
    score_candidate_v2,
)

__all__ = [
    "SignalScanner",
    "BUY_TYPES",
    "HORIZONS",
    "DEFAULT_MAX_BUY",
    "DEFAULT_HORIZON",
    "DEFAULT_WINDOW",
]

DEFAULT_HORIZON = 5
DEFAULT_WINDOW = 10
BUY_TYPES = ("B1", "B2", "B3")
#: 池化对照覆盖的周期（与详情页一致）
HORIZONS = (1, 3, 5, 10, 20)
#: 买入榜名额上限（可持仓数 10 的 2 倍），0 = 不限制
DEFAULT_MAX_BUY = 20
#: 单个标的最少日线根数（不足视为未覆盖，不参与池化）
MIN_BARS = 250


class _T4Signal:
    """把趋势延续候选包装成 ``score_candidate_v2`` 需要的信号形状。"""

    def __init__(self, candidate: dict):
        self.type = "T4"
        self.direction = 1
        self.uid = f"T4-{candidate['dt'].date().isoformat()}"
        self.price_trigger = candidate["price_trigger"]
        self.price_invalidate = candidate["price_invalidate"]
        self.dt = candidate["dt"]
        self.dt_confirm = candidate["dt_confirm"]
        self.strength = candidate["strength"]
        self.evidence = candidate["evidence"]


def _round(value):
    return None if value is None else round(value, 6)


class SignalScanner:
    def __init__(
        self,
        loader_factory=DailyBarLoader,
        engine_factory: Optional[Callable] = None,
        lookback_days: int = 730,
        adjust: str = "qfq",
    ):
        self._loader_factory = loader_factory
        self._engine_factory = engine_factory
        self.lookback_days = lookback_days
        self.adjust = adjust
        self._progress: Dict[str, object] = {}

    def _engine(self, params):
        if self._engine_factory is not None:
            return self._engine_factory(params)
        from ...QAIndicator.chan.engine import ChanEngine

        return ChanEngine(params)

    # ------------------------------------------------------------------
    def scan(
        self,
        horizon: int,
        window: int,
        basis: str,
        params,
        universe_limit: Optional[int],
        started: float | None = None,
        as_of: Optional[str] = None,
        max_buy: int = DEFAULT_MAX_BUY,
        buy_score: float = 75.0,
        watch_score: float = 50.0,
        use_minute: bool = True,
        progress_key: str = "default",
    ) -> Tuple[dict, dict]:
        started = time.time() if started is None else started
        loader = self._loader_factory()
        failures: List[str] = []
        try:
            as_of = as_of or loader.latest_complete_trade_date()
            rows = loader.symbols_on(as_of, limit=universe_limit)
            if not rows:
                return self._empty("unavailable", "最后完整交易日无标的", horizon, window), {}
            names = loader.names_for([str(r["code"]) for r in rows])
            start = (
                date.fromisoformat(as_of) - timedelta(days=self.lookback_days)
            ).isoformat()
            pairs = [(r["market"], r["code"]) for r in rows]
            engine = self._engine(params)

            records_by_horizon: Dict[int, List[dict]] = {h: [] for h in HORIZONS}
            raw_candidates: List[dict] = []
            fixture_by_symbol: Dict[str, object] = {}
            light_results: Dict[str, object] = {}
            covered = 0
            self._progress[progress_key] = {
                "done": 0, "total": len(pairs), "as_of": as_of,
                "updated": time.time(),
            }

            # 分块流式处理：单块读完即释放，避免全市场一次性驻留
            for offset in range(0, len(pairs), 100):
                chunk_pairs = pairs[offset:offset + 100]
                chunk_rows = rows[offset:offset + 100]
                batch = {}
                try:
                    batch = loader.load_batch(chunk_pairs, start, as_of, adjust=self.adjust)
                except Exception as exc:  # noqa: BLE001 - 半块重试后再降级
                    failures.append(f"chunk@{offset}: {type(exc).__name__}")
                    half = len(chunk_pairs) // 2
                    for sub in (chunk_pairs[:half], chunk_pairs[half:]):
                        try:
                            batch.update(loader.load_batch(sub, start, as_of, adjust=self.adjust))
                        except Exception as exc2:  # noqa: BLE001
                            failures.append(f"subchunk: {type(exc2).__name__}")
                for row in chunk_rows:
                    symbol = row["security_id"]
                    bars = batch.get(symbol)
                    if not bars or len(bars) < MIN_BARS:
                        failures.append(f"{symbol}: bars<{MIN_BARS}")
                        continue
                    for i, bar in enumerate(bars):
                        bar.idx = i
                    try:
                        result = engine.analyze(bars, symbol=symbol, freq="D")
                    except Exception as exc:  # noqa: BLE001
                        failures.append(f"{symbol}: {type(exc).__name__}")
                        continue
                    covered += 1
                    index = {b.dt.date(): i for i, b in enumerate(bars)}
                    recent_cutoff = len(bars) - window
                    window_signals = []
                    for signal in result.signals:
                        if signal.type not in BUY_TYPES or signal.dt_confirm is None:
                            continue
                        idx = index.get(signal.dt_confirm.date())
                        if idx is None:
                            continue
                        obs = signal.evidence.get("obs") or {}
                        record = {
                            "signal_type": signal.type,
                            "stage": (obs.get("trend_stage") or {}).get("stage"),
                            "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
                            "touched": (obs.get("pullback_zero") or {}).get("touched"),
                        }
                        for h in HORIZONS:
                            if idx + h < len(bars) and bars[idx].close > 0:
                                records_by_horizon[h].append({
                                    **record,
                                    "return": bars[idx + h].close / bars[idx].close - 1,
                                })
                        if idx >= recent_cutoff and getattr(signal, "status", None) not in ("invalidated", "expired"):
                            window_signals.append(signal)

                    trend_candidate = detect_trend_continuation(result, bars)
                    if not window_signals and trend_candidate is None:
                        continue
                    light_results[symbol] = SimpleNamespace(signals=result.signals)
                    for signal in window_signals:
                        # 评分按信号确认日装配指标，避免用未来数据给历史信号打分
                        idx_sig = index[signal.dt_confirm.date()]
                        metrics = build_metrics(result, bars, as_of_idx=idx_sig)
                        raw_candidates.append({
                            "symbol": symbol,
                            "name": names.get(str(symbol[2:]), ""),
                            "signal": signal,
                            "model_result": light_results[symbol],
                            "fixture": metrics,
                            "as_of_dt": metrics.as_of_dt,
                            "trend": False,
                        })
                    if trend_candidate is not None:
                        metrics = build_metrics(result, bars, as_of_idx=len(bars) - 1)
                        raw_candidates.append({
                            "symbol": symbol,
                            "name": names.get(str(symbol[2:]), ""),
                            "candidate": trend_candidate,
                            "model_result": light_results[symbol],
                            "fixture": metrics,
                            "as_of_dt": metrics.as_of_dt,
                            "trend": True,
                        })
                batch.clear()
                self._progress[progress_key].update(
                    {"done": min(offset + 100, len(pairs)), "updated": time.time()}
                )

            # 60 分钟（次级别）只对候选标的加载，避免全市场无谓读取
            minute_batch: Dict[str, List[object]] = {}
            minute_failures = 0
            minute_status = "not_requested"
            cand_symbols = sorted({entry["symbol"] for entry in raw_candidates})
            if use_minute and cand_symbols:
                try:
                    # 只取近 180 天，够算 60 分钟 MACD/MA20，避免全历史超时
                    minute_start = max(
                        start,
                        (date.fromisoformat(as_of) - timedelta(days=180)).isoformat(),
                    )
                    cand_pairs = [(sym[:2], sym[2:]) for sym in cand_symbols]
                    minute_batch = loader.load_min_batch(
                        cand_pairs, minute_start, as_of, chunk=50
                    )
                    minute_failures = len(getattr(loader, "last_minute_failures", []) or [])
                    for entry in raw_candidates:
                        bars_m = minute_batch.get(entry["symbol"]) or []
                        as_of_dt = entry.get("as_of_dt")
                        if as_of_dt is not None:
                            bars_m = [b for b in bars_m
                                      if getattr(b, "dt", None) is not None and b.dt <= as_of_dt]
                        attach_minute(entry["fixture"], bars_m)
                    minute_status = "available" if minute_batch else "empty"
                    if minute_failures:
                        minute_status = f"partial:{minute_failures}"
                except Exception as exc:  # noqa: BLE001 - 缺数据不影响日线评分
                    minute_status = f"unavailable:{type(exc).__name__}"
            elif not use_minute:
                minute_status = "disabled"
        finally:
            loader.close()

        candidates: List[dict] = []
        for entry in raw_candidates:
            fixture = entry["fixture"]
            trend_fields = {
                "ret20": _round(fixture.ret(20)),
                "ret60": _round(fixture.ret(60)),
                "vs_ma60": (None if fixture.ma[60] is None
                            else _round(fixture.close / fixture.ma[60] - 1)),
                "from_high120": (None if not fixture.high120
                                 else _round(fixture.close / fixture.high120 - 1)),
            }
            if entry["trend"]:
                candidate = entry["candidate"]
                scored = score_candidate_v2(
                    entry["model_result"], _T4Signal(candidate), fixture
                )
                candidates.append({
                    "security_id": entry["symbol"],
                    "code": str(entry["symbol"][2:]),
                    "name": entry["name"],
                    "signal_type": "T4",
                    "direction": "bullish",
                    "observed_on": candidate["dt"].date().isoformat(),
                    "confirmed_on": candidate["dt_confirm"].date().isoformat(),
                    "price_trigger": round(candidate["price_trigger"], 4),
                    "price_invalidate": round(candidate["price_invalidate"], 4),
                    "strength": candidate["strength"],
                    "grade": "normal",
                    "last_close": round(fixture.close, 4),
                    **trend_fields,
                    "stage": (candidate["evidence"]["obs"].get("trend_stage") or {}).get("stage"),
                    "below_zero": (candidate["evidence"]["obs"].get("zero_axis") or {}).get("below_zero"),
                    "touched": (candidate["evidence"]["obs"].get("pullback_zero") or {}).get("touched"),
                    "model": scored["model"],
                    "trade_side": scored["side"],
                    "score_v2": scored["score"],
                    "grade_v2": scored["grade"],
                    "score_parts_v2": scored["parts"],
                    "completeness": scored["completeness"],
                    "risk_reward": scored["risk_reward"],
                    "hard_filter": scored["hard_filter"],
                })
                continue
            signal = entry["signal"]
            scored = score_candidate_v2(entry["model_result"], signal, fixture)
            obs = signal.evidence.get("obs") or {}
            candidates.append({
                "security_id": entry["symbol"],
                "code": str(entry["symbol"][2:]),
                "name": entry["name"],
                "signal_type": signal.type,
                "direction": "bullish",
                "observed_on": signal.dt.date().isoformat(),
                "confirmed_on": signal.dt_confirm.date().isoformat(),
                "price_trigger": round(signal.price_trigger, 4),
                "price_invalidate": round(signal.price_invalidate, 4),
                "strength": round(signal.strength, 6),
                "grade": signal.grade,
                "last_close": round(fixture.close, 4),
                **trend_fields,
                "stage": (obs.get("trend_stage") or {}).get("stage"),
                "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
                "touched": (obs.get("pullback_zero") or {}).get("touched"),
                "model": scored["model"],
                "trade_side": scored["side"],
                "score_v2": scored["score"],
                "grade_v2": scored["grade"],
                "score_parts_v2": scored["parts"],
                "completeness": scored["completeness"],
                "risk_reward": scored["risk_reward"],
                "hard_filter": scored["hard_filter"],
            })

        if covered:
            state = "degraded" if failures and len(failures) > covered * 0.2 else "available"
        else:
            state = "failed" if failures else "unavailable"
        # 同一标的可能同时有标准买点与 T4：榜单只保留分数最高的一条
        best_by_symbol: Dict[str, dict] = {}
        duplicates_removed = 0
        for candidate in candidates:
            symbol = str(candidate["security_id"])
            current = best_by_symbol.get(symbol)
            if current is None or float(candidate["score_v2"] or 0) > float(current["score_v2"] or 0):
                if current is not None:
                    duplicates_removed += 1
                best_by_symbol[symbol] = candidate
            else:
                duplicates_removed += 1
        candidates = list(best_by_symbol.values())

        pooled = pooled_probability(records_by_horizon.get(horizon, []))
        pooled_by_horizon = {} if state == "failed" else {
            h: pooled_probability(records_by_horizon[h]) for h in HORIZONS
        }
        scored_items = []
        for candidate in candidates:
            prob = resolve_probability(candidate, pooled)
            item = {
                **{k: candidate[k] for k in (
                    "security_id", "name", "signal_type", "direction", "observed_on",
                    "confirmed_on", "price_trigger", "price_invalidate",
                    "strength", "grade", "last_close", "stage",
                    "touched", "below_zero")},
                **prob,
                "model": candidate.get("model"),
                "trade_side": candidate.get("trade_side"),
                "score": candidate.get("score_v2"),
                "score_parts": candidate.get("score_parts_v2"),
                "score_model": "v2",
                "grade_v2": candidate.get("grade_v2"),
                "completeness": candidate.get("completeness"),
                "risk_reward": candidate.get("risk_reward"),
                "hard_filter": candidate.get("hard_filter"),
                "ret20": candidate.get("ret20"),
                "ret60": candidate.get("ret60"),
                "vs_ma60": candidate.get("vs_ma60"),
                "from_high120": candidate.get("from_high120"),
            }
            scored_items.append(item)
        boards = assign_boards_v2(
            scored_items, buy_score=buy_score, watch_score=watch_score, max_buy=max_buy
        )
        items = boards["items"]
        payload = {
            "status": state,
            "meta": {
                "as_of": as_of,
                "horizon": horizon,
                "window": window,
                "basis": basis,
                "universe": len(rows),
                "covered": covered,
                "failed": len(failures),
                "failures": failures[:20],
                "candidates": len(items),
                "boards": boards["counts"],
                "thresholds": {"buy_score": buy_score, "watch_score": watch_score},
                "board_basis": boards["basis"],
                "score_model": "score_v2",
                "score_version": "v2.0",
                "minute_data": minute_status,
                "minute_symbols": len(minute_batch),
                "minute_failures": minute_failures,
                "minute_window_days": 180,
                "duplicates_removed": duplicates_removed,
                "fallback_used": boards.get("fallback_used", False),
                "grade_bands": "S+>=90,S>=85,A>=75,B>=65,C>=50,D<50",
                "thresholds_v2": {"buy": buy_score, "watch": watch_score},
                "max_buy": max_buy,
                "board_cutoffs": boards["cutoffs"],
                "corpus_signals": len(records_by_horizon.get(horizon, [])),
                "probability": "pooled_conditional_frequency",
                "validation_status": "in_sample_descriptive_not_oos",
                "params_hash": params.params_hash(),
                "elapsed_ms": int((time.time() - started) * 1000),
                "notes": [
                    "只读扫描：最后完整交易日 + 近 2 年日线（canonical QFQ）",
                    "上涨概率为全市场样本内历史频率，未做样本外校准",
                    "股票池取当前在市代码，含幸存者偏差",
                    "V2 评分：60 分钟子项按 stock_min 实际数据计分",
                ],
            },
            "items": items,
        }
        return payload, pooled_by_horizon

    def _empty(self, status: str, reason: str, horizon: int, window: int) -> dict:
        return {
            "status": status,
            "meta": {
                "as_of": None, "horizon": horizon, "window": window,
                "universe": 0, "covered": 0, "failed": 0, "candidates": 0,
                "corpus_signals": 0, "elapsed_ms": 0, "notes": [reason],
            },
            "items": [],
        }
