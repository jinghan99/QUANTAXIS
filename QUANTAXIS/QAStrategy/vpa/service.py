"""VPA research lifecycle: explicit dependencies, durable status and cancellation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
from .components import component
from .contracts import Evidence, InputUnavailable, RunContext, SHANGHAI, json_value, validate_identity
from .features import calculate_features, prepare_bars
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
               "maximum_holding_sessions"}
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
    if result["kind"] not in ("analyze", "replay", "backtest") or result["mode"] not in MODES:
        raise ValueError("supported kind and explicit research/PIT mode required")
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
        if not start <= fetch.iso_day(result.get("trade_start")) <= end:
            raise ValueError("trade_start outside input window")
        if not policy["stamp_policy_window"][0] <= result["trade_start"] <= result["end_date"] <= policy["stamp_policy_window"][1]:
            raise ValueError("unsupported: costs policy not admitted for requested dates")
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
        self.input_errors = (InputUnavailable, component("QAFetch", "calendar").CalendarUnavailable)
        self.policy = json.loads(Path(__file__).with_name("execution_policy_v1.json").read_text(encoding="utf-8"))
        self.code_version = code_version()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vpa-research")
        self.http_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vpa-read")
        self.lock = Lock()
        self.jobs: dict[str, tuple[Any, Event]] = {}

    def defaults(self) -> dict[str, Any]:
        return dict(self.inputs.defaults(), policy=self.policy, parameters=self.parameters.snapshot,
                    parameter_hash=self.parameters.hash, code_version=self.code_version)

    def _load(self, payload: dict[str, Any]) -> tuple[dict[str, Any], RunContext]:
        end = payload.get("cursor_date", payload["end_date"])
        loaded = self.inputs.load(payload["security_id"], payload["start_date"], end, payload.get("snapshot_id"))
        day = date.fromisoformat(end)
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

    def preflight(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(payload, self.policy, task=False)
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
        execution = self.inputs.execution_reference(request["security_id"], trade_start, request["end_date"])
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

    def chart(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(payload, self.policy, task=False)
        loaded, context = self._load(request)
        stock = loaded["stock"]
        chart_rows = []
        for _, row in stock.qfq_bars.iterrows():
            chart_rows.append({key: json_value(row[key]) for key in ("date", "open", "high", "low", "close", "volume", "amount")})
        result = VPAStrategy(self.parameters).analyze(context, stock).to_dict()
        indicators = []
        if result["status"] != "unavailable":
            frame = calculate_features(prepare_bars(context, stock, self.parameters), self.parameters)
            for _, row in frame.iterrows():
                indicators.append({key: json_value(row[key]) if row[key] == row[key] else None
                                   for key in ("date", "relative_volume", "relative_spread", "atr")})
        return {"status": result["status"], "security_id": request["security_id"], "mode": request["mode"],
                "snapshot_id": loaded["snapshot_id"], "bars": chart_rows, "indicators": indicators,
                "analysis": result, "price_basis": "qfq_at_cursor_or_end_anchor",
                "volume_unit": "100-share lots", "available_at": loaded["available_at"].isoformat(),
                "historical_pit_verified": request["mode"] == "pit" and result["status"] != "unavailable"}

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(payload, self.policy)
        if not self.repository.ready():
            raise RuntimeError("Research collections/indexes not initialized; explicit --initialize required")
        fingerprint = stable_hash({key: value for key, value in request.items() if key != "request_id"})
        task = {"run_id": str(uuid4()), "request_id": request["request_id"], "request_hash": fingerprint,
                "environment": "dev", "strategy_id": "vpa", "status": "queued", "phase": "queued",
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
                execution = self.inputs.execution_reference(request["security_id"], request["trade_start"], request["end_date"])
                result = run_backtest(bars, self.parameters, self.policy, request, execution,
                                      context.decision_time, loaded["actions"], stock.raw_bars,
                                      is_cancelled, progress)
            result.update(mode=request["mode"], run_id=run_id, environment="dev", strategy_id="vpa",
                          security_id=request["security_id"], snapshot_id=loaded["snapshot_id"],
                          historical_pit_verified=request["mode"] == "pit" and result["status"] in ("completed", "partial"),
                          parameter_hash=self.parameters.hash, parameter_version=self.parameters.version,
                          policy_hash=stable_hash(self.policy), code_version=self.code_version,
                          date_window=[request["start_date"], request.get("cursor_date", request["end_date"])],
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
        self.executor.shutdown(wait=True, cancel_futures=False)
        self.http_executor.shutdown(wait=True, cancel_futures=False)
