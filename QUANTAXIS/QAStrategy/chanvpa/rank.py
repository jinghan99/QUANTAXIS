"""沪市 B2 上涨概率榜单：预筛 → 完整 ChanVPA → 池化概率排序。

口径
----
- 股票池：``stock_list`` 中 ``market=SH`` 的 A 股，默认排除 ST/退；
- 只统计**已确认 B2**（B1/B3 尚未实现，不能计入）；
- 预筛：批量读 canonical QFQ + 缠论引擎，保留最近 ``window`` 根内确认过 B2 的股票；
- 完整分析：仅对候选调用 ``ChanVpaStrategy``（严格证据），取最新 B2 的评分与结构；
- 排序：用候选池历史 B2 的 ``horizon`` 日收益做池化条件频率
  （``chan.board.pooled_probability`` / ``resolve_probability``），
  ``up_probability`` 降序，同分按评分、确认日；
- 结果按 ``as_of`` 落盘缓存（默认 ``~/.local/share/quantaxis-local/chanvpa_rank``）；
  同一 ``as_of`` 直接读缓存，新交易日自动失效。

副作用：只读行情/日历；只写本地缓存 JSON；不写 MongoDB、不下单。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, datetime, time as dtime, timedelta
from typing import Any, Callable, Iterable, Optional, Sequence

from QUANTAXIS.QAData.chanvpa.bars import normalize_security_id
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAStrategy.chan.board import pooled_probability

from .contracts import make_context
from .strategy import ChanVpaStrategy

__all__ = [
    "ChanVpaRanker",
    "RankCache",
    "RankRequest",
    "build_universe",
    "collect_records",
    "rank_rows",
    "recent_b2_codes",
]

LOGGER = logging.getLogger(__name__)
HORIZONS = (1, 3, 5, 10, 20)
DEFAULT_HORIZON = 5
DEFAULT_WINDOW = 10
DEFAULT_LOOKBACK = 730
DEFAULT_LIMIT = 100
MIN_SAMPLES = 20
#: 个股经验贝叶斯收缩强度：n 小的时候更靠近池基准。
PRIOR_STRENGTH = 10.0
#: 算法版本；口径变化时递增，使旧缓存失效。
RANK_ALGORITHM_VERSION = 10
A_SHARE_PREFIXES = ("600", "601", "603", "605", "688", "689")
INACTIVE_NAME_MARKERS = ("ST", "退")


def _is_st(name: Optional[str]) -> bool:
    text = (name or "").upper()
    return any(marker in text for marker in INACTIVE_NAME_MARKERS)


def build_universe(rows: Iterable[dict], *, exclude_st: bool = True) -> list[dict]:
    """从 ``stock_list`` 行构造沪市 A 股池；返回去重后的 ``{code, security_id, name}``。"""
    seen: set[str] = set()
    universe: list[dict] = []
    for row in rows:
        code = str(row.get("code") or "")
        market = str(row.get("market") or "SH").upper()
        if market != "SH" or not code.startswith(A_SHARE_PREFIXES):
            continue
        if exclude_st and _is_st(row.get("name")):
            continue
        security_id = f"SH:{code}"
        if security_id in seen:
            continue
        seen.add(security_id)
        universe.append({"code": code, "security_id": security_id, "name": row.get("name")})
    universe.sort(key=lambda item: item["security_id"])
    return universe


def recent_b2_codes(
    results: dict[str, Any], *, window: int
) -> dict[str, list[Any]]:
    """返回 ``{security_id: [确认日窗口内的 B2 Signal]}``。"""
    out: dict[str, list[Any]] = {}
    for security_id, result in results.items():
        bars = getattr(result, "bars_raw", [])
        if not bars:
            continue
        last_index = len(bars) - 1
        index = {bar.dt.date(): i for i, bar in enumerate(bars)}
        hits = []
        for signal in getattr(result, "signals", []):
            if getattr(signal, "type", "") != "B2" or getattr(signal, "direction", 0) <= 0:
                continue
            if getattr(signal, "status", None) in ("invalidated", "expired"):
                continue
            confirmed = getattr(signal, "dt_confirm", None)
            if confirmed is None:
                continue
            position = index.get(confirmed.date())
            if position is not None and last_index - position <= window:
                hits.append(signal)
        if hits:
            out[security_id] = hits
    return out


def collect_records(
    result: Any, horizon: int, *, security_id: str
) -> list[dict]:
    """该股历史已确认 B2 的 ``horizon`` 日收益（只统计已走完的）。"""
    bars = list(getattr(result, "bars_raw", []))
    if len(bars) <= horizon:
        return []
    index = {bar.dt.date(): i for i, bar in enumerate(bars)}
    records = []
    for signal in getattr(result, "signals", []):
        if getattr(signal, "type", "") != "B2" or getattr(signal, "direction", 0) <= 0:
            continue
        confirmed = getattr(signal, "dt_confirm", None)
        if confirmed is None:
            continue
        position = index.get(confirmed.date())
        if position is None or position + horizon >= len(bars):
            continue
        base = float(bars[position].close)
        if base <= 0:
            continue
        obs = (getattr(signal, "evidence", {}) or {}).get("obs") or {}
        records.append({
            "security_id": security_id,
            "signal_type": "B2",
            "stage": (obs.get("trend_stage") or {}).get("stage"),
            "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
            "touched": (obs.get("pullback_zero") or {}).get("touched"),
            "return": float(bars[position + horizon].close) / base - 1,
        })
    return records


def rank_rows(
    rows: Sequence[dict], *, limit: int, ranking: str = "composite"
) -> list[dict]:
    """综合分/概率降序 → 评分 → 确认日；None 排最后。"""
    primary_key = "composite" if ranking == "composite" else "up_probability"
    secondary_key = "up_probability" if ranking == "composite" else "composite"

    def key(row: dict):
        primary = row.get(primary_key)
        secondary = row.get(secondary_key)
        return (
            primary if primary is not None else -1.0,
            secondary if secondary is not None else -1.0,
            row.get("score") or 0.0,
            row.get("confirmed_on") or "",
        )

    ordered = sorted(rows, key=key, reverse=True)[: max(0, int(limit))]
    for position, row in enumerate(ordered, start=1):
        row["rank"] = position
    return ordered


class RankCache:
    """按 ``(as_of, request)`` 落盘的 JSON 缓存；临时文件 + 原子替换。"""

    def __init__(self, directory: pathlib.Path | str | None = None, keep_days: int = 30):
        env = os.environ.get("QA_CHANVPA_RANK_CACHE_DIR")
        self.directory = pathlib.Path(
            directory or env or (pathlib.Path.home() / ".local/share/quantaxis-local/chanvpa_rank"))
        self.keep_days = max(1, int(keep_days))

    def _path(self, key: str) -> pathlib.Path:
        return self.directory / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.json"

    def load(self, key: str, as_of: str) -> Optional[dict]:
        path = self._path(key)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if payload.get("key") != key or payload.get("as_of") != as_of:
            return None
        return payload.get("payload")

    def save(self, key: str, as_of: str, payload: dict) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self._path(key)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(
                {"key": key, "as_of": as_of, "generated_at": datetime.now().isoformat(),
                 "payload": payload}, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, path)
            self._prune()
        except OSError:
            pass

    def _prune(self) -> None:
        cutoff = time.time() - self.keep_days * 86400
        try:
            for path in self.directory.glob("*.json"):
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
        except OSError:
            pass


@dataclass(frozen=True)
class RankRequest:
    scope: str = "sh"
    horizon: int = DEFAULT_HORIZON
    window: int = DEFAULT_WINDOW
    exclude_st: bool = True
    lookback_days: int = DEFAULT_LOOKBACK
    limit: int = DEFAULT_LIMIT
    ranking: str = "b2_probability"

    def validate(self) -> "RankRequest":
        if self.scope != "sh":
            raise ValueError("scope 目前仅支持 sh")
        if self.horizon not in HORIZONS:
            raise ValueError(f"horizon 必须为 {HORIZONS}")
        if not 1 <= self.window <= 60:
            raise ValueError("window 需在 1..60")
        if not 250 <= self.lookback_days <= 2000:
            raise ValueError("lookback_days 需在 250..2000")
        if not 1 <= self.limit <= 200:
            raise ValueError("limit 需在 1..200")
        if self.ranking not in ("composite", "b2_probability"):
            raise ValueError("ranking 可选 composite / b2_probability")
        return self

    def key(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def cache_key(self) -> str:
        """缓存键不包含 limit：limit 只影响返回行数，不应触发重新扫描。"""
        payload = asdict(self)
        payload.pop("limit", None)
        return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class ChanVpaRanker:
    """扫描编排 + 缓存 + warming 状态；不写数据库。"""

    def __init__(
        self,
        database: Any,
        source: Any,
        params: Any,
        vpa_parameters: Any,
        *,
        code_version: str = "chanvpa-phase4",
        cache: Optional[RankCache] = None,
        max_workers: int = 3,
        loader_factory: Optional[Callable[[], Any]] = None,
        engine_factory: Optional[Callable[[], Any]] = None,
        strategy_factory: Optional[Callable[[], Any]] = None,
        chunk_size: int = 400,
    ) -> None:
        self.database = database
        self.source = source
        self.params = params
        self.vpa_parameters = vpa_parameters
        self.code_version = code_version
        self.cache = cache or RankCache()
        self.max_workers = max(1, int(max_workers))
        self.chunk_size = max(50, int(chunk_size))
        self._loader_factory = loader_factory
        self._engine_factory = engine_factory
        self._strategy_factory = strategy_factory
        self._lock = threading.Lock()
        self._states: dict[str, dict[str, Any]] = {}
        self._memory: dict[str, dict[str, Any]] = {}
        self._threads: dict[str, threading.Thread] = {}

    # ------------------------------------------------------------------
    def request(self, request: RankRequest, *, force: bool = False) -> dict[str, Any]:
        request.validate()
        as_of = self._latest_complete()
        if as_of is None:
            return {
                "status": "unavailable",
                "reason": "无法确定最新完整交易日",
                "rows": [],
            }
        key = f"{request.cache_key()}|{as_of}|v{RANK_ALGORITHM_VERSION}"
        with self._lock:
            if not force:
                cached = self._memory.get(key) or self.cache.load(key, as_of)
                if cached is not None:
                    self._memory[key] = cached
                    return self._with_limit(cached, request.limit)
            thread = self._threads.get(key)
            if thread is not None and thread.is_alive():
                return self._warming(key, as_of, request)
            state = {
                "status": "warming", "phase": "queued", "done": 0, "total": 0,
                "started_at": datetime.now().isoformat(), "updated": time.time(),
                "error": None,
            }
            self._states[key] = state
            thread = threading.Thread(
                target=self._run, args=(key, as_of, request), name="qa-chanvpa-rank", daemon=True)
            self._threads[key] = thread
            thread.start()
        return self._warming(key, as_of, request)

    # ------------------------------------------------------------------
    @staticmethod
    def _with_limit(payload: dict[str, Any], limit: int) -> dict[str, Any]:
        if payload.get("status") not in ("available", "degraded"):
            return payload
        clone = dict(payload)
        clone["rows"] = list(payload.get("rows") or [])[: max(0, int(limit))]
        clone["request"] = {**(payload.get("request") or {}), "limit": int(limit)}
        return clone

    def _latest_complete(self) -> Optional[str]:
        try:
            loader = self._loader_factory() if self._loader_factory else DailyBarLoader(
                collection=self.database.stock_day)
            return str(loader.latest_complete_trade_date())
        except Exception:  # noqa: BLE001 - 由调用方落 unavailable
            return None

    def _warming(self, key: str, as_of: str, request: RankRequest) -> dict[str, Any]:
        state = self._states.get(key) or {}
        total = int(state.get("total") or 0)
        done = int(state.get("done") or 0)
        return {
            "status": "warming",
            "as_of": as_of,
            "phase": state.get("phase"),
            "done": done,
            "total": total,
            "progress": round(done / total, 4) if total else 0.0,
            "request": asdict(request),
            "ranking": request.ranking,
            "started_at": state.get("started_at"),
            "rows": [],
            "notes": ["首次扫描需要预筛沪市全部 A 股并对候选做完整分析，请稍候。"],
        }

    def _run(self, key: str, as_of: str, request: RankRequest) -> None:
        try:
            payload = self._scan(as_of, request, key)
        except Exception as exc:  # noqa: BLE001 - 保留失败原因
            LOGGER.exception("ChanVPA rank scan failed: %s", key)
            payload = {
                "status": "failed",
                "as_of": as_of,
                "reason": f"{type(exc).__name__}: {exc}",
                "rows": [],
                "request": asdict(request),
            "ranking": request.ranking,
            }
        with self._lock:
            self._states[key] = {
                **(self._states.get(key) or {}),
                "status": payload["status"],
                "updated": time.time(),
                "error": payload.get("reason"),
                "done": (payload.get("coverage") or {}).get("analyzed", 0),
                "total": (payload.get("coverage") or {}).get("candidates", 0),
            }
            if payload["status"] in ("available", "degraded"):
                self._memory[key] = payload
                self.cache.save(key, as_of, payload)
            elif payload["status"] == "failed":
                # 失败结果留在内存，避免页面每次 GET 都重新触发数分钟扫描；
                # 用户点「刷新榜单」(force=True) 才会重试。
                self._memory[key] = payload

    # ------------------------------------------------------------------
    def _scan(self, as_of: str, request: RankRequest, key: str) -> dict[str, Any]:
        started = time.time()
        loader = self._loader_factory() if self._loader_factory else DailyBarLoader(
            collection=self.database.stock_day)
        rows = list(self.database.stock_list.find(
            {"market": "SH"}, {"_id": 0, "code": 1, "name": 1}))
        universe = build_universe(rows, exclude_st=request.exclude_st)
        excluded = len(rows) - len(universe)
        if not universe:
            return {"status": "unavailable", "as_of": as_of, "rows": [],
                    "reason": "沪市股票池为空", "request": asdict(request)}

        snapshot = self.database.stock_day_qfq_canonical.find_one(
            {"environment": "dev", "status": "completed"},
            {"_id": 0, "snapshot_id": 1})
        if not snapshot or not snapshot.get("snapshot_id"):
            return {"status": "unavailable", "as_of": as_of, "rows": [],
                    "reason": "缺少 canonical QFQ 快照", "request": asdict(request)}
        snapshot_id = str(snapshot["snapshot_id"])

        start = (date.fromisoformat(as_of) - timedelta(days=request.lookback_days)).isoformat()
        engine = self._engine_factory() if self._engine_factory else ChanEngine(ChanParams())
        candidates: dict[str, list[Any]] = {}
        records: list[dict] = []
        returns_by_stock: dict[str, list[float]] = {}
        prefiltered = 0
        failed_prefilter: list[str] = []

        codes = [item["code"] for item in universe]
        total_chunks = (len(codes) + self.chunk_size - 1) // self.chunk_size
        for chunk_index, offset in enumerate(range(0, len(codes), self.chunk_size), start=1):
            chunk = codes[offset:offset + self.chunk_size]
            self._update(key, phase="prefilter", done=chunk_index, total=total_chunks)
            try:
                docs = list(self.database.stock_day_qfq.find(
                    {"snapshot_id": snapshot_id, "market": "SH", "code": {"$in": chunk},
                     "date": {"$gte": start, "$lte": as_of}},
                    {"_id": 0, "code": 1, "date": 1, "open": 1, "high": 1, "low": 1,
                     "close": 1, "vol": 1, "amount": 1},
                ).batch_size(5000))
            except Exception as exc:  # noqa: BLE001
                failed_prefilter.append(f"chunk@{offset}: {type(exc).__name__}")
                continue
            grouped: dict[str, list[dict]] = {}
            for doc in docs:
                grouped.setdefault(str(doc["code"]), []).append(doc)
            for code, items in grouped.items():
                if len(items) < self.params.minimum_bars:
                    continue
                items.sort(key=lambda item: item["date"])
                bars = [
                    RawBar(
                        symbol=f"SH{code}",
                        dt=datetime.combine(date.fromisoformat(item["date"]), dtime.min),
                        open=float(item["open"]), high=float(item["high"]),
                        low=float(item["low"]), close=float(item["close"]),
                        vol=float(item.get("vol") or 0), amount=float(item.get("amount") or 0),
                        freq="D", idx=index,
                    )
                    for index, item in enumerate(items)
                ]
                try:
                    result = engine.analyze(bars, symbol=f"SH{code}", freq="D")
                except Exception as exc:  # noqa: BLE001
                    failed_prefilter.append(f"SH{code}: {type(exc).__name__}")
                    continue
                history = collect_records(result, request.horizon, security_id=f"SH:{code}")
                if history:
                    records.extend(history)
                    returns_by_stock[f"SH:{code}"] = [row["return"] for row in history]
                hits = recent_b2_codes({f"SH:{code}": result}, window=request.window)
                if hits:
                    candidates.update(hits)
                prefiltered += 1

        if not candidates:
            payload = {
                "status": "available",
                "as_of": as_of,
                "generated_at": datetime.now().isoformat(),
                "request": asdict(request),
            "ranking": request.ranking,
                "coverage": {"universe": len(universe), "excluded": excluded,
                             "prefiltered": prefiltered, "candidates": 0,
                             "analyzed": 0, "with_signal": 0, "failed": len(failed_prefilter)},
                "pooled": {"horizon": request.horizon, "sample_size": 0},
                "rows": [],
                "notes": ["最近窗口内没有确认的 B2。"],
                "elapsed_seconds": round(time.time() - started, 1),
            }
            return payload

        analyzed: list[dict[str, Any]] = []
        failures: list[str] = list(failed_prefilter)
        total = len(candidates)
        self._update(key, phase="analyze", done=0, total=total)
        strategy_factory = self._strategy_factory or (lambda: ChanVpaStrategy(
            params=self.params, vpa_parameters=self.vpa_parameters, code_version=self.code_version))
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="qa-chanvpa-rank") as pool:
            futures = {
                pool.submit(self._analyze_one, security_id, start, as_of, strategy_factory,
                            request):
                security_id for security_id in candidates
            }
            for done, future in enumerate(as_completed(futures), start=1):
                security_id = futures[future]
                self._update(key, phase="analyze", done=done, total=total)
                try:
                    item = future.result()
                except Exception as exc:  # noqa: BLE001
                    failures.append(f"{security_id}: {type(exc).__name__}: {exc}")
                    continue
                if item is None:
                    failures.append(f"{security_id}: 无确认 B2")
                    continue
                analyzed.append(item["row"])

        pooled = pooled_probability(records, min_samples=MIN_SAMPLES) if records else {
            "base": {"status": "insufficient_samples", "sample_size": 0},
            "by_type": {}, "buckets": {}, "min_samples": MIN_SAMPLES,
        }
        base_stats = pooled.get("base") or {}
        base_up = base_stats.get("up_probability")
        for row in analyzed:
            row.pop("_record", None)
            own = returns_by_stock.get(row["security_id"]) or []
            n = len(own)
            if base_up is None:
                row.update({"up_probability": None, "down_probability": None,
                            "flat_probability": None, "basis": "insufficient_samples",
                            "sample_size": n, "edge": None})
                continue
            if n == 0:
                up = float(base_up)
                basis = "base_rate"
            else:
                ups = sum(1 for value in own if value > 0)
                up = (ups + PRIOR_STRENGTH * float(base_up)) / (n + PRIOR_STRENGTH)
                basis = "stock_shrunk"
            downs = sum(1 for value in own if value < 0)
            flats = max(0, n - ups - downs) if n else 0
            row.update({
                "up_probability": round(up, 6),
                "down_probability": round(downs / n, 6) if n else None,
                "flat_probability": round(flats / n, 6) if n else None,
                "basis": basis,
                "sample_size": n,
                "edge": round(up - float(base_up), 6),
            })
        rows_sorted = rank_rows(analyzed, limit=200, ranking=request.ranking)
        payload = {
            "status": "available",
            "as_of": as_of,
            "generated_at": datetime.now().isoformat(),
            "request": asdict(request),
            "ranking": request.ranking,
            "coverage": {
                "universe": len(universe), "excluded": excluded,
                "prefiltered": prefiltered, "candidates": total,
                "analyzed": len(analyzed), "with_signal": len(analyzed),
                "failed": len(failures),
            },
            "pooled": {
                "horizon": request.horizon,
                "sample_size": (pooled.get("base") or {}).get("sample_size", 0),
                "up_probability": (pooled.get("base") or {}).get("up_probability"),
                "basis": "pooled_conditional_frequency",
                "min_samples": MIN_SAMPLES,
                "prior_strength": PRIOR_STRENGTH,
            },
            "rows": rows_sorted,
            "notes": [
                "概率 = 个股历史 B2 的 horizon 日上涨率向池基准做经验贝叶斯收缩；未做样本外验证。",
                "只统计已确认 B2；B1/B3 未实现，不参与榜单。",
                "股票池为当前 stock_list 的沪市 A 股，退市股缺失。",
            ],
            "elapsed_seconds": round(time.time() - started, 1),
        }
        if failures:
            payload["failures"] = failures[:50]
            if len(analyzed) == 0:
                payload["status"] = "failed"
                payload["reason"] = "全部候选分析失败"
        return payload

    def _analyze_one(
        self, security_id: str, start: str, as_of: str, strategy_factory: Callable, request: RankRequest
    ) -> Optional[dict[str, Any]]:
        loaded = self.source.load(security_id, start, as_of)
        context = make_context(loaded, code_version=self.code_version)
        analysis = strategy_factory().analyze(loaded, context)
        if analysis.chan_result is None:
            return None
        window_hits = recent_b2_codes({security_id: analysis.chan_result}, window=request.window)
        if not window_hits:
            return None
        latest = max(
            analysis.signals,
            key=lambda item: item["structure_state"]["confirmed_on"] or "")
        bars = list(analysis.bars)
        index = {bar.dt.date().isoformat(): i for i, bar in enumerate(bars)}
        confirmed_on = latest["structure_state"]["confirmed_on"]
        position = index.get(confirmed_on or "")
        signal_by_uid = {
            getattr(item, "uid", ""): item for item in analysis.chan_result.signals
        }
        chan_signal = signal_by_uid.get(latest["structure_state"].get("signal_uid"))
        obs = ((getattr(chan_signal, "evidence", {}) or {}).get("obs") or {}) if chan_signal else {}
        record = {
            "security_id": security_id,
            "signal_type": "B2",
            "stage": (obs.get("trend_stage") or {}).get("stage"),
            "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
            "touched": (obs.get("pullback_zero") or {}).get("touched"),
            "return": 0.0,
        }
        history = collect_records(analysis.chan_result, request.horizon, security_id=security_id)
        score_system = (analysis.meta or {}).get("score_system") or {}
        gates = score_system.get("gates") or {}
        advice = score_system.get("advice") or {}
        return {
            "row": {
                "security_id": security_id,
                "composite": score_system.get("composite"),
                "phase": gates.get("phase"),
                "phase_label": gates.get("phase_label"),
                "decision": gates.get("decision"),
                "advice": advice.get("label"),
                "advice_tone": advice.get("tone"),
                "name": analysis.name,
                "confirmed_on": confirmed_on,
                "observed_on": latest["structure_state"]["observed_on"],
                "score": latest.get("score_total"),
                "grade": latest.get("grade"),
                "executable": latest.get("executable"),
                "close": analysis.meta.get("last_close"),
                "stop": latest.get("stop_price"),
                "rr": latest.get("rr"),
                "pullback_ratio": latest.get("pullback_volume_ratio"),
                "confirm_age_bars": (len(bars) - 1 - position) if position is not None else None,
                "_record": record,
            },
            "records": history,
        }

    def _update(self, key: str, **fields: Any) -> None:
        with self._lock:
            state = self._states.setdefault(key, {})
            state.update(fields)
            state["updated"] = time.time()
