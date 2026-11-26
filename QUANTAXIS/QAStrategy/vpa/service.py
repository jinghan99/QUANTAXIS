"""VPA research lifecycle: explicit dependencies, durable status and cancellation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from dataclasses import asdict
from datetime import date, datetime, time, timezone
from decimal import Decimal
from hashlib import sha256
import json
import logging
from pathlib import Path
from threading import Event, Lock
from time import monotonic
from typing import Any
from uuid import uuid4

from .backtest import run_backtest
from .components import base_component, component
from .contracts import Evidence, InputUnavailable, RunContext, SHANGHAI, json_value, validate_identity
from .features import calculate_features, prepare_bars
from .intraday import analyze_intraday
from .parameters import VPAParameters
from .replay import frames
from .strategy import VPAStrategy

LOGGER = logging.getLogger("quantaxis.vpa")
MODES = ("retrospective_reconstruction", "pit")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_hash(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def code_version() -> str:
    root = Path(__file__).resolve().parents[3]
    digest = sha256()
    for owner in ("QAFetch", "QAData", "QAIndicator", "QAStrategy", "QIFI", "QAMarket", "QASU", "QAWebServer"):
        folder = root / "QUANTAXIS" / owner / "vpa"
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(str(path.relative_to(root)).replace("\\", "/").encode())
                digest.update(path.read_bytes())
    return "vpa-tree-sha256:" + digest.hexdigest()


def validate_request(payload: Any, policy: dict[str, Any], *, task: bool = True) -> dict[str, Any]:
    allowed = {"kind", "security_id", "start_date", "end_date", "snapshot_id", "mode", "request_id",
               "cursor_date", "trade_start", "initial_cash", "maximum_position_fraction", "costs",
               "maximum_holding_sessions", "timeframe"}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise ValueError("JSON object with supported VPA request fields required")
    result = dict(payload)
    validate_identity(result.get("security_id"))
    fetch = component("QAFetch", "inputs")
    start, end = fetch.iso_day(result.get("start_date")), fetch.iso_day(result.get("end_date"))
    if start > end or end > datetime.now(SHANGHAI).date():
        raise ValueError("invalid/future date window")
    result.setdefault("kind", "analyze")
    result.setdefault("mode", "retrospective_reconstruction")
    result.setdefault("timeframe", "day")
    if result["timeframe"] not in ("day", "60min"):
        raise ValueError("timeframe must be day or 60min")
    if result["kind"] not in ("analyze", "replay", "backtest") or result["mode"] not in MODES:
        raise ValueError("supported kind and explicit research/PIT mode required")
    if result["timeframe"] != "day":
        if result["kind"] != "analyze":
            raise ValueError("60min supports analyze only; replay/backtest are daily-only")
        if result["mode"] != "retrospective_reconstruction":
            raise ValueError("60min supports retrospective analysis only; PIT is daily-only")
    if "cursor_date" in result and not start <= fetch.iso_day(result["cursor_date"]) <= end:
        raise ValueError("cursor_date outside window")
    if result.get("snapshot_id") is not None and (not isinstance(result["snapshot_id"], str)
                                                 or not 1 <= len(result["snapshot_id"]) <= 100):
        raise ValueError("snapshot_id length=1..100 required")
    if result["kind"] == "backtest":
        market = component("QAMarket", "execution")
        cash = market.decimal_value(result.get("initial_cash"), "initial_cash", Decimal("1"))
        fraction = market.decimal_value(result.get("maximum_position_fraction"), "maximum_position_fraction", Decimal("0.0001"))
        if cash > Decimal("100000000") or fraction > 1:
            raise ValueError("research cash <=100000000 and position fraction <=1 required")
        holding = result.get("maximum_holding_sessions")
        if type(holding) is not int or not 1 <= holding <= 2000:
            raise ValueError("maximum_holding_sessions=1..2000 required")
        trade_start = fetch.iso_day(result.get("trade_start"))
        if not start <= trade_start <= end:
            raise ValueError("trade_start outside input window")
        window_start, window_end = (fetch.iso_day(day) for day in policy["stamp_policy_window"])
        if not window_start <= trade_start <= end <= window_end:
            raise ValueError(
                "unsupported: costs policy not admitted for requested dates; "
                f"requested trade_start={trade_start} end_date={end}; "
                f"v1 costs policy admits trade_start>={window_start} and end_date<={window_end} "
                f"(sell stamp duty 0.05% since {window_start})")
        market.Costs.from_mapping(result.get("costs"))
        result["initial_cash"], result["maximum_position_fraction"] = str(cash), str(fraction)
    if task:
        result.setdefault("request_id", str(uuid4()))
        if not isinstance(result["request_id"], str) or not 1 <= len(result["request_id"]) <= 100:
            raise ValueError("request_id length=1..100 required")
    return result


class ResearchService:
    def __init__(self, inputs: Any, repository: Any, parameters: VPAParameters, *, owner_host: str):
        if not isinstance(owner_host, str) or not owner_host.strip():
            raise ValueError("explicit research owner_host required")
        self.inputs, self.repository, self.parameters = inputs, repository, parameters
        self.owner_host = owner_host
        self.input_errors = (InputUnavailable,
                             base_component("QAFetch", "trading_calendar").CalendarUnavailable)
        self.policy = json.loads(Path(__file__).with_name("execution_policy_v1.json").read_text(encoding="utf-8"))
        self.code_version = code_version()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vpa-research")
        self.http_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vpa-read")
        self.lock = Lock()
        self.jobs: dict[str, tuple[Any, Event]] = {}
        # Chart analysis is deterministic for one data/parameter/code version but
        # costs several seconds on a full daily history. Keep a small in-process
        # LRU so repeated page entries do not recompute it. The key includes the
        # snapshot and content hashes, so data revisions invalidate naturally.
        self._analysis_cache: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()
        self._analysis_cache_lock = Lock()
        self._analysis_cache_max = 16
        self._analysis_cache_ttl = 1800.0

    def _analysis_cache_key(self, request: dict[str, Any], loaded: dict[str, Any]) -> tuple[Any, ...]:
        stock = loaded.get("stock")
        evidence = getattr(stock, "qfq_evidence", None)
        version = getattr(evidence, "version", None) or loaded.get("raw_content_hash")
        return (
            self.code_version,
            request["security_id"],
            request.get("timeframe", "day"),
            request["mode"],
            loaded.get("snapshot_id"),
            loaded.get("effective_start"),
            loaded.get("effective_end"),
            loaded.get("raw_content_hash"),
            version,
            self.parameters.hash,
        )

    def _cache_get(self, key: tuple[Any, ...]) -> dict[str, Any] | None:
        instant = monotonic()
        with self._analysis_cache_lock:
            cached = self._analysis_cache.get(key)
            if cached is None:
                return None
            expires_at, value = cached
            if expires_at <= instant:
                self._analysis_cache.pop(key, None)
                return None
            self._analysis_cache.move_to_end(key)
            return value

    def _cache_put(self, key: tuple[Any, ...], value: dict[str, Any]) -> None:
        with self._analysis_cache_lock:
            self._analysis_cache[key] = (monotonic() + self._analysis_cache_ttl, value)
            self._analysis_cache.move_to_end(key)
            while len(self._analysis_cache) > self._analysis_cache_max:
                self._analysis_cache.popitem(last=False)

    def _analysis_daily(self, request: dict[str, Any], loaded: dict[str, Any],
                        context: RunContext) -> tuple[dict[str, Any], bool]:
        key = self._analysis_cache_key(request, loaded)
        cached = self._cache_get(key)
        if cached is not None:
            return cached, True
        result = VPAStrategy(self.parameters).analyze(context, loaded["stock"]).to_dict()
        if result.get("status") in ("completed", "partial"):
            self._cache_put(key, result)
        return result, False

    def _analysis_intraday(self, request: dict[str, Any], loaded: dict[str, Any],
                           bars: Any, context: RunContext) -> tuple[dict[str, Any], bool]:
        key = self._analysis_cache_key(request, loaded)
        cached = self._cache_get(key)
        if cached is not None:
            return cached, True
        result = analyze_intraday(context, bars, self.parameters).to_dict()
        if result.get("status") in ("completed", "partial"):
            self._cache_put(key, result)
        return result, False

    def defaults(self) -> dict[str, Any]:
        return dict(self.inputs.defaults(), policy=self.policy, parameters=self.parameters.snapshot,
                    parameter_hash=self.parameters.hash, code_version=self.code_version)

    def _load(self, payload: dict[str, Any]) -> tuple[dict[str, Any], RunContext]:
        requested_end = payload.get("cursor_date", payload["end_date"])
        loaded = self.inputs.load(payload["security_id"], payload["start_date"], requested_end,
                                  payload.get("snapshot_id"))
        # Context date follows the snapshot coverage actually loaded; partial windows are reported.
        day = date.fromisoformat(loaded["effective_end"])
        decision = (datetime.combine(day, time(15, 10), SHANGHAI) if payload["mode"] == "pit"
                    else datetime.now(SHANGHAI))
        calendar = loaded["calendar"]
        context = RunContext(str(uuid4()), "dev", "vpa", self.code_version, day, decision,
                             calendar["sessions"], Evidence("official_exchange_calendar", calendar["data_version"],
                                                             day, calendar["available_at"]))
        if payload["mode"] == "pit" and payload["kind"] in ("replay", "backtest"):
            for frame in (loaded["stock"].raw_bars, loaded["stock"].qfq_bars):
                for _, row in frame.iterrows():
                    captured = datetime.fromisoformat(row["fetched_at"])
                    boundary = datetime.combine(row["date"], time(15, 10), SHANGHAI)
                    if captured.utcoffset() is None or captured > boundary:
                        raise InputUnavailable("PIT replay requires independently available historical bar vintages")
            if calendar["available_at"] > datetime.combine(loaded["stock"].raw_bars.iloc[0]["date"], time(15, 10), SHANGHAI):
                raise InputUnavailable("calendar was not available at the first historical decision")
        return loaded, context

    def _load_intraday(self, payload: dict[str, Any]):
        loaded = self.inputs.load_intraday(payload["security_id"], payload["start_date"],
                                           payload["end_date"])
        prepare = component("QAData", "intraday").prepare_intraday_bars
        bars = prepare(loaded["raw_bars"], security_id=payload["security_id"],
                       parameters=self.parameters,
                       as_of_datetime=datetime.now(SHANGHAI))
        day = date.fromisoformat(loaded["effective_end"])
        decision = datetime.fromisoformat(loaded["last_bar_time"])
        trading_dates = tuple(sorted({date.fromisoformat(value)
                                      for value in loaded["raw_bars"]["trade_date"]}))
        context = RunContext(
            str(uuid4()), "dev", "vpa", self.code_version, day, decision, trading_dates,
            Evidence("project_daily_calendar", loaded["calendar"]["data_version"], day,
                     loaded["calendar"]["available_at"]))
        return loaded, bars, context

    def intraday_chart(self, request: dict[str, Any], *, include_analysis: bool = True) -> dict[str, Any]:
        loaded, bars, context = self._load_intraday(request)
        result = self._analysis_intraday(request, loaded, bars, context)[0] if include_analysis else None
        chart_rows = [{key: json_value(row[key]) for key in
                       ("date", "open", "high", "low", "close", "volume", "amount")}
                      for _, row in bars.iterrows()]
        chart_rows = [dict(row, date=row["date"].isoformat() if hasattr(row["date"], "isoformat")
                           else str(row["date"])) for row in chart_rows]
        indicators = []
        try:
            frame = calculate_features(bars, self.parameters)
        except InputUnavailable:
            frame = None
        if frame is not None:
            for _, row in frame.iterrows():
                indicators.append({"date": row["date"].isoformat(),
                                   "relative_volume": (None if row["relative_volume"] != row["relative_volume"] else json_value(row["relative_volume"])),
                                   "relative_spread": (None if row["relative_spread"] != row["relative_spread"] else json_value(row["relative_spread"])),
                                   "atr": (None if row["atr"] != row["atr"] else json_value(row["atr"]))})
        return {"status": result["status"] if result is not None else "ready", "timeframe": "60min",
                "security_id": request["security_id"], "mode": request["mode"],
                "snapshot_id": loaded["snapshot_id"], "snapshot_kind": loaded["snapshot_kind"],
                "bars": chart_rows, "indicators": indicators, "analysis": result,
                "analysis_status": "ready" if include_analysis else "deferred",
                "price_basis": loaded["price_basis"], "volume_unit": loaded["volume_unit"],
                "available_at": loaded["available_at"].isoformat(),
                "security_name": loaded.get("security_name"),
                "security_source": loaded.get("security_source"),
                "latest_raw": loaded.get("latest_raw"),
                "snapshot_latest_date": loaded.get("bar_time"),
                "bar_time": loaded.get("bar_time"),
                "coverage": loaded["coverage"],
                "snapshot_coverage": {"start": loaded["effective_start"],
                                      "end": loaded["effective_end"]},
                "requested_start": loaded["requested_start"],
                "requested_end": loaded["requested_end"],
                "effective_start": loaded["effective_start"],
                "effective_end": loaded["effective_end"],
                "error": ((result.get("errors") or [None])[0] if result is not None else None),
                "historical_pit_verified": False}

    def _intraday_preflight(self, request: dict[str, Any]) -> dict[str, Any]:
        checks = []
        try:
            loaded, bars, _context = self._load_intraday(request)
            ready = True
            checks.append({"component": "intraday_inputs", "status": "ready"})
        except InputUnavailable as exc:
            loaded, bars, ready = None, None, False
            checks.append({"component": "intraday_inputs", "status": "unavailable",
                           "reason": str(exc)})
        store_ready = self.repository.ready()
        checks.append({"component": "research_persistence",
                       "status": "ready" if store_ready else "unavailable"})
        return {"status": "ready" if ready else "unavailable", "timeframe": "60min",
                "analysis_ready": ready, "chart_ready": ready, "backtest_ready": False,
                "historical_pit_verified": False, "mode": request["mode"],
                "snapshot_id": loaded["snapshot_id"] if loaded else None,
                "bar_count": len(bars) if bars is not None else 0,
                "bar_time": loaded.get("bar_time") if loaded else None,
                "coverage": loaded.get("coverage") if loaded else None,
                "checks": checks}

    def preflight(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(payload, self.policy, task=False)
        if request.get("timeframe") == "60min":
            return self._intraday_preflight(request)
        checks = []
        loaded, context = self._load(request)
        try:
            prepare_bars(context, loaded["stock"], self.parameters)
            ready = True
            checks.append({"component": "analysis_inputs", "status": "ready"})
        except InputUnavailable as exc:
            ready = False
            checks.append({"component": "analysis_inputs", "status": "unavailable", "reason": str(exc)})
        if loaded["unexpected_dates"] or loaded["missing_raw"] or loaded["missing_qfq"]:
            checks.append({"component": "calendar_coverage", "status": "unavailable",
                           "missing_raw": loaded["missing_raw"], "missing_qfq": loaded["missing_qfq"],
                           "unexpected_dates": loaded["unexpected_dates"]})
        trade_start = request.get("trade_start", request["start_date"])
        execution = self.inputs.execution_reference(request["security_id"], trade_start,
                                                    loaded["effective_end"])
        execution_ready = False
        execution_reason = "Per-day listing/ST/suspension/limits/lot source evidence is missing"
        if execution is not None:
            days = [day for index, day in enumerate(context.trading_dates)
                    if index + 1 >= self.parameters.minimum_bars and day.isoformat() >= trade_start]
            try:
                component("QAMarket", "execution").validate_reference(execution, request["security_id"], days,
                                                                      context.decision_time, request["mode"])
                execution_ready = bool(days)
                execution_reason = None if days else "No trading sessions after warmup"
            except (ValueError, KeyError, TypeError) as exc:
                execution_reason = str(exc)
        checks.append({"component": "historical_execution", "status": "ready" if execution_ready else "unavailable",
                       "reason": execution_reason})
        store_ready = self.repository.ready()
        checks.append({"component": "research_persistence", "status": "ready" if store_ready else "unavailable"})
        return {"status": "ready" if ready else "unavailable", "analysis_ready": ready,
                "chart_ready": True, "backtest_ready": ready and execution_ready and store_ready,
                "historical_pit_verified": request["mode"] == "pit" and ready,
                "mode": request["mode"], "snapshot_id": loaded["snapshot_id"],
                "bar_count": len(loaded["stock"].raw_bars), "checks": checks,
                "available_at": loaded["available_at"].isoformat(), "stored_anchor": loaded["stored_anchor"]}

    def chart(self, payload: dict[str, Any], *, include_analysis: bool = True) -> dict[str, Any]:
        request = validate_request(payload, self.policy, task=False)
        if request.get("timeframe") == "60min":
            return self.intraday_chart(request, include_analysis=include_analysis)
        loaded, context = self._load(request)
        stock = loaded["stock"]
        chart_rows = []
        for _, row in stock.qfq_bars.iterrows():
            chart_rows.append({key: json_value(row[key]) for key in ("date", "open", "high", "low", "close", "volume", "amount")})
        result = self._analysis_daily(request, loaded, context)[0] if include_analysis else None
        indicators = []
        try:
            frame = calculate_features(prepare_bars(context, stock, self.parameters), self.parameters)
        except InputUnavailable:
            frame = None
        if frame is not None:
            for _, row in frame.iterrows():
                indicators.append({key: json_value(row[key]) if row[key] == row[key] else None
                                   for key in ("date", "relative_volume", "relative_spread", "atr")})
        return {"status": result["status"] if result is not None else "ready",
                "security_id": request["security_id"], "mode": request["mode"],
                "timeframe": "day",
                "snapshot_id": loaded["snapshot_id"], "bars": chart_rows, "indicators": indicators,
                "snapshot_kind": loaded.get("snapshot_kind"),
                "analysis": result, "analysis_status": "ready" if include_analysis else "deferred",
                "price_basis": "qfq_at_cursor_or_end_anchor",
                "volume_unit": "100-share lots", "available_at": loaded["available_at"].isoformat(),
                "security_name": loaded.get("security_name"),
                "security_source": loaded.get("security_source"),
                "latest_raw": loaded.get("latest_raw"),
                "snapshot_latest_date": loaded.get("snapshot_latest_date"),
                "coverage": loaded["coverage"], "snapshot_coverage": loaded["snapshot_coverage"],
                "requested_start": loaded["requested_start"], "requested_end": loaded["requested_end"],
                "effective_start": loaded["effective_start"], "effective_end": loaded["effective_end"],
                "error": ((result.get("errors") or [None])[0] if result is not None else None),
                "historical_pit_verified": (request["mode"] == "pit" and result is not None
                                            and result["status"] != "unavailable")}

    def chart_analysis(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Return only the analysis block, reusing the per-version LRU cache."""
        request = validate_request(payload, self.policy, task=False)
        if request.get("timeframe") == "60min":
            loaded, bars, context = self._load_intraday(request)
            result, cached = self._analysis_intraday(request, loaded, bars, context)
        else:
            loaded, context = self._load(request)
            result, cached = self._analysis_daily(request, loaded, context)
        return {"status": result.get("status"), "analysis": result,
                "analysis_status": "ready", "cached": cached,
                "snapshot_id": loaded.get("snapshot_id"),
                "timeframe": request.get("timeframe", "day"),
                "security_id": request["security_id"], "mode": request["mode"]}

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(payload, self.policy)
        if not self.repository.ready():
            raise RuntimeError("Research collections/indexes not initialized; explicit --initialize required")
        fingerprint = stable_hash({key: value for key, value in request.items() if key != "request_id"})
        task = {"run_id": str(uuid4()), "request_id": request["request_id"], "request_hash": fingerprint,
                "environment": "dev", "strategy_id": "vpa", "status": "queued", "phase": "queued",
                "kind": request["kind"], "security_id": request["security_id"],
                "timeframe": request.get("timeframe", "day"),
                "created_at": utc_now(), "request": request, "cancel_requested": False, "progress": 0.0,
                "code_version": self.code_version, "parameter_version": self.parameters.version,
                "parameter_hash": self.parameters.hash, "policy_hash": stable_hash(self.policy),
                "owner_host": self.owner_host, "events": [], "errors": []}
        admitted, fresh = self.repository.admit(task)
        if fresh:
            cancelled = Event()
            with self.lock:
                future = self.executor.submit(self._execute, task, cancelled)
                self.jobs[task["run_id"]] = (future, cancelled)
            future.add_done_callback(lambda _: self._forget(task["run_id"]))
        return admitted

    def _forget(self, run_id: str) -> None:
        with self.lock:
            self.jobs.pop(run_id, None)

    def _execute(self, task: dict[str, Any], cancelled: Event) -> None:
        run_id, request = task["run_id"], task["request"]
        if request.get("timeframe") == "60min":
            self._execute_intraday(task, cancelled)
            return
        try:
            last_check = 0.0

            def is_cancelled() -> bool:
                nonlocal last_check
                if cancelled.is_set():
                    return True
                instant = monotonic()
                if instant - last_check >= 0.5:
                    stored = self.repository.get(run_id)
                    if stored is not None and stored.get("cancel_requested"):
                        cancelled.set()
                    last_check = instant
                return cancelled.is_set()

            self.repository.update(run_id, status="running", phase="loading", started_at=utc_now())
            loaded, context = self._load(request)
            if request["kind"] == "backtest" and loaded["coverage"] != "full":
                raise InputUnavailable(
                    "backtest requires full snapshot coverage; available "
                    f"{loaded['effective_start']}..{loaded['effective_end']}")
            context = RunContext(run_id, context.environment, context.strategy_id, context.code_version,
                                 context.as_of_date, context.decision_time, context.trading_dates, context.calendar_evidence)
            stock = loaded["stock"]
            bars = prepare_bars(context, stock, self.parameters)
            for source in loaded["calendar"]["sources"]:
                self.repository.save_reference(dict(source, kind="calendar", environment="dev"))
            self.repository.update(run_id, phase="computing", total=len(bars), processed=0)

            def progress(processed: int, total: int) -> None:
                self.repository.update(run_id, processed=processed, total=total,
                                       progress=processed / total if total else 0)

            if is_cancelled():
                result = {"status": "cancelled", "events": [], "trades": []}
            elif request["kind"] == "analyze":
                result = VPAStrategy(self.parameters).analyze(context, stock).to_dict()
                result["trades"] = []
            elif request["kind"] == "replay":
                series, last = [], None
                for frame in frames(bars, self.parameters, is_cancelled):
                    last = frame
                    series.append({"date": frame["date"], "bias": frame["outlook"]["bias"],
                                   "stage": frame["outlook"]["stage_hypothesis"],
                                   "event_count": len(frame["events"])})
                    if len(series) % 10 == 0:
                        progress(frame["bar_index"] + 1, len(bars))
                result = {"status": "cancelled" if cancelled.is_set() else "completed" if last else "unavailable",
                          "frame_series": series, "last_frame": {key: value for key, value in last.items() if key != "events"} if last else None,
                          "events": last["events"] if last else [], "trades": []}
            else:
                execution = self.inputs.execution_reference(request["security_id"], request["trade_start"],
                                                            loaded["effective_end"])
                result = run_backtest(bars, self.parameters, self.policy, request, execution,
                                      context.decision_time, loaded["actions"], stock.raw_bars,
                                      is_cancelled, progress)
            result.update(mode=request["mode"], run_id=run_id, environment="dev", strategy_id="vpa",
                          timeframe="day",
                          security_id=request["security_id"], snapshot_id=loaded["snapshot_id"],
                          snapshot_kind=loaded.get("snapshot_kind"),
                          historical_pit_verified=request["mode"] == "pit" and result["status"] in ("completed", "partial"),
                          parameter_hash=self.parameters.hash, parameter_version=self.parameters.version,
                          policy_hash=stable_hash(self.policy), code_version=self.code_version,
                          date_window=[loaded["effective_start"], loaded["effective_end"]],
                          coverage=loaded["coverage"], snapshot_coverage=loaded["snapshot_coverage"],
                          decision_time=context.decision_time.isoformat(), raw_available_at=loaded["available_at"].isoformat(),
                          raw_content_hash=loaded["raw_content_hash"], stored_anchor=loaded["stored_anchor"],
                          production_eligible=False, executable=False)
            self.repository.save_result(run_id, json_value(result))
            LOGGER.info("environment=dev strategy=vpa run_id=%s security=%s status=%s", run_id,
                        request["security_id"], result["status"])
        except InputUnavailable as exc:
            self.repository.update(run_id, terminal=True, status="unavailable", phase="finished", errors=[str(exc)], finished_at=utc_now())
        except ValueError as exc:
            self.repository.update(run_id, terminal=True, status="unavailable", phase="finished", errors=[str(exc)], finished_at=utc_now())
        except Exception as exc:
            LOGGER.exception("environment=dev strategy=vpa run_id=%s failed", run_id)
            self.repository.update(run_id, terminal=True, status="failed", phase="finished",
                                   errors=[f"{type(exc).__name__}: {exc}"], finished_at=utc_now())

    def _execute_intraday(self, task: dict[str, Any], cancelled: Event) -> None:
        run_id, request = task["run_id"], task["request"]
        try:
            self.repository.update(run_id, status="running", phase="loading", started_at=utc_now())
            loaded, bars, context = self._load_intraday(request)
            self.repository.update(run_id, phase="computing", total=len(bars), processed=0)
            if cancelled.is_set():
                result = {"status": "cancelled", "events": [], "outlook": {}, "features": {},
                          "structure": {}, "errors": ["cancelled before computation"]}
            else:
                result = analyze_intraday(context, bars, self.parameters).to_dict()
            result.update(
                mode=request["mode"], run_id=run_id, environment="dev", strategy_id="vpa",
                security_id=request["security_id"], timeframe="60min",
                snapshot_id=loaded["snapshot_id"], price_basis=loaded["price_basis"],
                bar_time=loaded["bar_time"], bar_date=loaded["bar_date"],
                date_window=[loaded["effective_start"], loaded["effective_end"]],
                coverage=loaded["coverage"], bar_count=len(bars),
                historical_pit_verified=False, parameter_hash=self.parameters.hash,
                parameter_version=self.parameters.version, policy_hash=stable_hash(self.policy),
                code_version=self.code_version, production_eligible=False, executable=False)
            self.repository.save_result(run_id, json_value(result))
            LOGGER.info("environment=dev strategy=vpa run_id=%s security=%s timeframe=60min status=%s",
                        run_id, request["security_id"], result["status"])
        except InputUnavailable as exc:
            self.repository.update(run_id, terminal=True, status="unavailable", phase="finished",
                                   errors=[str(exc)], finished_at=utc_now())
        except ValueError as exc:
            self.repository.update(run_id, terminal=True, status="unavailable", phase="finished",
                                   errors=[str(exc)], finished_at=utc_now())
        except Exception as exc:
            LOGGER.exception("environment=dev strategy=vpa run_id=%s timeframe=60min failed", run_id)
            self.repository.update(run_id, terminal=True, status="failed", phase="finished",
                                   errors=[f"{type(exc).__name__}: {exc}"], finished_at=utc_now())

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        result = self.repository.request_cancel(run_id)
        with self.lock:
            job = self.jobs.get(run_id)
            if job is not None:
                job[1].set()
        return result

    def import_reference(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("kind") != "execution" or payload.get("environment") != "dev":
            raise ValueError("dev execution-evidence JSON required")
        validate_identity(payload.get("security_id"))
        for key in ("source_url", "source", "data_version", "available_at", "start_date", "end_date"):
            if not isinstance(payload.get(key), str) or not payload[key].strip():
                raise ValueError("reference field required: " + key)
        if datetime.fromisoformat(payload["available_at"]).utcoffset() is None:
            raise ValueError("reference availability requires timezone")
        daily = payload.get("daily_status")
        if not isinstance(daily, list) or not 1 <= len(daily) <= self.parameters.maximum_bars:
            raise ValueError("bounded nonempty daily_status required")
        market = component("QAMarket", "execution")
        days = []
        for status in daily:
            day = date.fromisoformat(status["date"])
            market.validate_status(status, day)
            days.append(day)
        if sorted(set(days)) != days:
            raise ValueError("ordered unique execution dates required")
        return self.repository.save_reference(payload)

    def close(self) -> None:
        with self.lock:
            for _, event in self.jobs.values():
                event.set()
        with self._analysis_cache_lock:
            self._analysis_cache.clear()
        self.executor.shutdown(wait=True, cancel_futures=False)
        self.http_executor.shutdown(wait=True, cancel_futures=False)
