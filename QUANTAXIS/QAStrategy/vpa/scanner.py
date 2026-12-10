"""Daily VPA scan over every security with a canonical daily series.

The scanner only reads market data and writes its own scan receipts. It never
creates accounts, places orders, or promotes a research signal to execution.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from math import isfinite
import logging
import os
import re
from threading import Event, Lock
from time import monotonic
from typing import Any
from uuid import uuid4

from .components import component
from .contracts import Evidence, InputUnavailable, RunContext, SHANGHAI, json_value
from .intraday import analyze_intraday
from .strategy import VPAStrategy

TERMINAL = ("completed", "partial", "failed", "cancelled")
LOGGER = logging.getLogger("quantaxis.vpa")
IDENTITY = re.compile(r"^(SH|SZ|BJ):[0-9]{6}$")
TIMEFRAMES = ("day", "60min")


class DailyVpaScanner:
    def __init__(self, inputs: Any, repository: Any, parameters: Any, *,
                 code_version: str, owner_host: str, workers: int = 2,
                 lookback_days: int = 420, maximum_securities: int = 10000,
                 intraday_lookback_days: int = 60):
        if not isinstance(owner_host, str) or not owner_host.strip():
            raise ValueError("explicit scan owner_host required")
        if not 1 <= int(workers) <= 8:
            raise ValueError("workers=1..8 required")
        if not 150 <= int(lookback_days) <= 3660:
            raise ValueError("lookback_days=150..3660 required")
        if not 20 <= int(intraday_lookback_days) <= 3660:
            raise ValueError("intraday_lookback_days=20..3660 required")
        self.inputs, self.repository, self.parameters = inputs, repository, parameters
        self.code_version, self.owner_host = code_version, owner_host
        self.workers, self.lookback_days = int(workers), int(lookback_days)
        self.intraday_lookback_days = int(intraday_lookback_days)
        self.maximum_securities = int(maximum_securities)
        self.db = inputs.db
        self._lock = Lock()
        self._running = False
        self._cancel = Event()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vpa-scan-job")

    # ------------------------------------------------------------------ helpers
    def latest_raw_date(self) -> str:
        row = next(self.db.stock_day.find(
            {}, {"_id": 0, "date": 1}, max_time_ms=30000
        ).sort("date", -1).limit(1), None)
        if not row:
            raise ValueError("stock_day has no stored bars; run collection first")
        return row["date"]

    def latest_intraday_date(self) -> str:
        row = next(self.db.stock_min.find(
            {"type": "60min"}, {"_id": 0, "date": 1}, max_time_ms=30000
        ).sort("date", -1).limit(1), None)
        if not row:
            raise ValueError("stock_min has no stored 60-minute bars; run hourly collection first")
        return row["date"]

    def universe(self, timeframe: str = "day") -> list[dict[str, Any]]:
        if timeframe not in TIMEFRAMES:
            raise ValueError("timeframe must be day or 60min")
        if timeframe == "60min":
            # 60 分钟候选集来自 canonical 日线快照（约 5.6k 条、走索引），不再对
            # 109 万条分钟线做全量 $group：冷缓存下该聚合会超过 maxTimeMS，
            # 整次扫描在写入运行回执之前就中断。没有分钟线或分钟线不足的证券
            # 由单证券读取返回 unavailable/partial，计数如实计入回执。
            canonical = self.db.stock_day_qfq_canonical.find(
                {"environment": "dev", "status": "completed"},
                {"_id": 0, "security_id": 1}, max_time_ms=30000)
            identities = {row["security_id"] for row in canonical}
            if not identities:
                identities = {row["security_id"] for row in self.db.stock_list.find(
                    {"market": {"$in": ["SH", "SZ", "BJ"]}},
                    {"_id": 0, "security_id": 1}, max_time_ms=30000)}
            rows = list(self.db.stock_list.find(
                {"security_id": {"$in": sorted(identities)}},
                {"_id": 0, "security_id": 1, "name": 1}, max_time_ms=30000
            ).sort([("market", 1), ("code", 1)]))
            return rows[:self.maximum_securities]
        canonical = {row["security_id"] for row in self.db.stock_day_qfq_canonical.find(
            {"environment": "dev", "status": "completed"}, {"_id": 0, "security_id": 1},
            max_time_ms=30000)}
        rows = list(self.db.stock_list.find(
            {"market": {"$in": ["SH", "SZ", "BJ"]}},
            {"_id": 0, "security_id": 1, "name": 1}, max_time_ms=30000
        ).sort([("market", 1), ("code", 1)]).limit(self.maximum_securities))
        if canonical:
            rows = [row for row in rows if row["security_id"] in canonical]
        return rows

    def cancel(self) -> None:
        self._cancel.set()

    def start(self, *, as_of_date: str | None = None,
              securities: list[str] | None = None, limit: int | None = None,
              timeframe: str = "day") -> str:
        """Queue a scan in the background and return its run id immediately."""
        if timeframe not in TIMEFRAMES:
            raise ValueError("timeframe must be day or 60min")
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= self.maximum_securities):
            raise ValueError(f"limit=1..{self.maximum_securities} required")
        if securities is not None:
            if not isinstance(securities, list) or not securities:
                raise ValueError("securities must be a nonempty list")
            if any(not isinstance(item, str) or not IDENTITY.fullmatch(item) for item in securities):
                raise ValueError("securities must be SH|SZ|BJ:NNNNNN identities")
        if as_of_date is not None:
            date.fromisoformat(as_of_date)
        active = self.repository.active_run(timeframe=timeframe)
        if active is not None:
            raise RuntimeError(f"another VPA scan is running: run_id={active.get('run_id')}")
        run_id = uuid4().hex
        future = self._executor.submit(self.run, as_of_date=as_of_date,
                                       securities=securities, limit=limit,
                                       run_id=run_id, timeframe=timeframe)
        future.add_done_callback(
            lambda done: self._log_failure(done, run_id, as_of_date, timeframe))
        return run_id

    def _log_failure(self, future, run_id: str, as_of_date: str | None,
                     timeframe: str) -> None:
        """Queued scan 失败时必须留下终态回执，否则接口已返回的 run_id 查不到。"""
        try:
            future.result()
            return
        except Exception as exc:  # noqa: BLE001 - 记录原始异常后落库
            LOGGER.exception("queued VPA scan failed")
            self._record_failed_run(run_id, as_of_date, timeframe, exc)

    def _record_failed_run(self, run_id: str, as_of_date: str | None,
                           timeframe: str, exc: BaseException) -> None:
        try:
            if self.repository.get_run(run_id) is not None:
                return
            self.repository.start_run(run_id, as_of_date or "", 0, timeframe=timeframe)
            self.repository.finish_run(
                run_id, "failed", processed=0, succeeded=0, failed=0,
                unavailable=0, skipped=0, as_of_date=as_of_date,
                reasons=[f"{type(exc).__name__}: {exc}"])
        except Exception:
            LOGGER.exception("could not persist failed VPA run %s", run_id)

    def close(self) -> None:
        self._cancel.set()
        self._executor.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------------- scan
    @staticmethod
    def _run_status(cancelled: bool, counters: dict[str, int]) -> str:
        """运行终态：只有全部可算且无失败才算 completed。

        ``unavailable`` 表示输入不可用（例如当日复权因子尚未落库），属于降级而不是
        成功；只要存在 unavailable 或 failed，运行必须标记为 partial。
        """
        if cancelled:
            return "cancelled"
        if counters.get("failed") or counters.get("unavailable"):
            return "partial"
        return "completed"

    def run(self, *, as_of_date: str | None = None, securities: list[str] | None = None,
            limit: int | None = None, run_id: str | None = None,
            timeframe: str = "day") -> dict[str, Any]:
        if timeframe not in TIMEFRAMES:
            raise ValueError("timeframe must be day or 60min")
        with self._lock:
            if self._running:
                raise RuntimeError("a daily VPA scan is already running")
            self._running = True
            self._cancel.clear()
        run_id = run_id or uuid4().hex
        started = monotonic()
        try:
            active = self.repository.active_run(timeframe=timeframe)
            if active is not None:
                raise RuntimeError(
                    f"another VPA scan is running: run_id={active.get('run_id')}")
            as_of = as_of_date or (self.latest_raw_date() if timeframe == "day"
                                   else self.latest_intraday_date())
            if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= self.maximum_securities):
                raise ValueError(f"limit=1..{self.maximum_securities} required")
            if securities is not None:
                universe = [{"security_id": security_id, "name": None}
                            for security_id in securities]
            else:
                universe = self.universe(timeframe)
            if limit is not None:
                universe = universe[:limit]
            lookback = self.lookback_days if timeframe == "day" else self.intraday_lookback_days
            start = (date.fromisoformat(as_of) - timedelta(days=lookback)).isoformat()
            self.repository.start_run(
                run_id, as_of, len(universe), timeframe=timeframe,
                start_date=start, workers=self.workers, lookback_days=lookback,
                code_version=self.code_version, parameter_version=self.parameters.version,
                owner_host=self.owner_host, owner_pid=os.getpid())
            counters = {"succeeded": 0, "failed": 0, "unavailable": 0, "skipped": 0}
            reasons: list[str] = []
            futures = {}
            with ThreadPoolExecutor(max_workers=self.workers,
                                    thread_name_prefix="vpa-scan") as pool:
                for security in universe:
                    if self._cancel.is_set():
                        break
                    futures[pool.submit(self._scan_one, run_id, security,
                                        start, as_of, timeframe)] = security
                for index, future in enumerate(as_completed(futures), 1):
                    security = futures[future]
                    try:
                        receipt = future.result()
                    except Exception as exc:  # defensive: _scan_one normally catches
                        receipt = {"status": "failed", "security_id": security["security_id"],
                                   "error_type": type(exc).__name__, "error": str(exc)}
                    status = receipt.get("status")
                    if status in ("completed", "partial"):
                        counters["succeeded"] += 1
                    elif status in ("unavailable", "stale"):
                        counters["unavailable"] += 1
                    elif status == "skipped":
                        counters["skipped"] += 1
                    else:
                        counters["failed"] += 1
                        if len(reasons) < 50:
                            reasons.append(f"{receipt.get('security_id')}: {receipt.get('error')}")
                    if index % 10 == 0 or index == len(futures):
                        self.repository.update_run(
                            run_id, processed=index, **counters,
                            current_security=receipt.get("security_id"),
                            progress=round(index / len(futures), 6) if futures else 1.0)
            cancelled = self._cancel.is_set()
            status = self._run_status(cancelled, counters)
            self.repository.finish_run(
                run_id, status, processed=len(futures), **counters,
                elapsed_seconds=round(monotonic() - started, 3),
                reasons=reasons, as_of_date=as_of, timeframe=timeframe)
            return {"status": status, "run_id": run_id, "as_of_date": as_of,
                    "timeframe": timeframe, "total": len(futures), **counters,
                    "elapsed_seconds": round(monotonic() - started, 3)}
        finally:
            with self._lock:
                self._running = False

    def _scan_one(self, run_id: str, security: dict[str, Any], start: str,
                  as_of: str, timeframe: str = "day") -> dict[str, Any]:
        if timeframe == "60min":
            return self._scan_one_intraday(run_id, security, start, as_of)
        security_id = security["security_id"]
        if self._cancel.is_set():
            return {"status": "skipped", "security_id": security_id, "reason": "cancelled"}
        try:
            loaded = self.inputs.load(security_id, start, as_of)
            stock = loaded["stock"]
            if stock.qfq_bars.empty:
                raise InputUnavailable("empty QFQ window")
            day = date.fromisoformat(loaded["effective_end"])
            context = RunContext(
                str(uuid4()), "dev", "vpa", self.code_version, day,
                datetime.now(SHANGHAI), loaded["calendar"]["sessions"],
                Evidence("official_exchange_calendar", loaded["calendar"]["data_version"],
                         day, loaded["calendar"]["available_at"]))
            result = VPAStrategy(self.parameters).analyze(context, stock).to_dict()
            outlook = result.get("outlook") or {}
            probability = outlook.get("probability")
            alerts = (outlook.get("alerts") or {}).get("summary") or {}
            events = result.get("events") or []
            analysis_errors = list(result.get("errors") or [])
            critical = int(alerts.get("critical") or 0)
            warning = int(alerts.get("warning") or 0)
            info = int(alerts.get("info") or 0)
            edge = 0.0
            if isinstance(probability, dict):
                value = probability.get("edge")
                if isinstance(value, (int, float)) and isfinite(float(value)):
                    edge = abs(float(value))
            attention = 5 * critical + 3 * warning + info + min(5.0, edge * 100)
            last = stock.qfq_bars.iloc[-1]
            document = {
                "security_id": security_id,
                "name": security.get("name") or loaded.get("security_name"),
                "as_of_date": as_of, "bar_date": str(last["date"]),
                "status": "completed" if result.get("status") == "completed" else
                          "partial" if result.get("status") == "partial" else "unavailable",
                "bias": outlook.get("bias"), "stage_hypothesis": outlook.get("stage_hypothesis"),
                "evidence_strength": outlook.get("evidence_strength"),
                "validation_status": outlook.get("validation_status"),
                "probability": probability,
                "alerts": {"critical": alerts.get("critical", 0),
                           "warning": alerts.get("warning", 0),
                           "info": alerts.get("info", 0)},
                "attention_score": round(attention, 6),
                "errors": analysis_errors[:5],
                "error": (analysis_errors[0] if result.get("status") == "unavailable" else None),
                "event_count": len(events),
                "latest_events": [
                    {key: event.get(key) for key in
                     ("observed_on", "confirmed_on", "kind", "direction", "status")}
                    for event in events[-5:]
                ],
                "last_close": float(last["close"]),
                "coverage": loaded.get("coverage"),
                "snapshot_id": loaded.get("snapshot_id"),
                "snapshot_kind": loaded.get("snapshot_kind"),
                "effective_start": loaded.get("effective_start"),
                "effective_end": loaded.get("effective_end"),
                "bar_count": len(stock.qfq_bars),
                "run_id": run_id,
                "parameter_version": self.parameters.version,
                "parameter_hash": self.parameters.hash,
                "code_version": self.code_version,
                "environment": "dev",
                "production_eligible": False,
            }
            self.repository.save_scan(json_value(document))
            return {"status": document["status"], "security_id": security_id,
                    "bar_date": document["bar_date"]}
        except (InputUnavailable, ValueError, KeyError) as exc:
            document = {"security_id": security_id, "name": security.get("name"),
                        "as_of_date": as_of, "status": "unavailable", "run_id": run_id,
                        "error_type": type(exc).__name__, "error": str(exc),
                        "environment": "dev", "production_eligible": False}
            self.repository.save_scan(document)
            return {"status": "unavailable", "security_id": security_id,
                    "error": str(exc)}
        except Exception as exc:
            document = {"security_id": security_id, "name": security.get("name"),
                        "as_of_date": as_of, "status": "failed", "run_id": run_id,
                        "error_type": type(exc).__name__, "error": str(exc),
                        "environment": "dev", "production_eligible": False}
            self.repository.save_scan(document)
            return {"status": "failed", "security_id": security_id,
                    "error_type": type(exc).__name__, "error": str(exc)}

    def _scan_one_intraday(self, run_id: str, security: dict[str, Any], start: str,
                           as_of: str) -> dict[str, Any]:
        security_id = security["security_id"]
        if self._cancel.is_set():
            return {"status": "skipped", "security_id": security_id, "reason": "cancelled"}
        try:
            loaded = self.inputs.load_intraday(security_id, start, as_of)
            raw_bars = loaded["raw_bars"]
            # 保留原“分钟线不足 minimum_bars 不参与分析”的口径，但改为单证券判断，
            # 不再对全库分钟线做聚合。
            minimum = int(getattr(self.parameters, "minimum_bars", 0) or 0)
            if len(raw_bars) < minimum:
                raise InputUnavailable(
                    f"only {len(raw_bars)} intraday bars, minimum_bars={minimum}")
            prepare = component("QAData", "intraday").prepare_intraday_bars
            bars = prepare(raw_bars, security_id=security_id,
                           parameters=self.parameters,
                           as_of_datetime=datetime.now(SHANGHAI))
            day = date.fromisoformat(loaded["effective_end"])
            context = RunContext(
                str(uuid4()), "dev", "vpa", self.code_version, day,
                datetime.fromisoformat(loaded["last_bar_time"]),
                tuple(sorted({date.fromisoformat(value)
                              for value in loaded["raw_bars"]["trade_date"]})),
                Evidence("project_daily_calendar", loaded["calendar"]["data_version"],
                         day, loaded["calendar"]["available_at"]))
            result = analyze_intraday(context, bars, self.parameters).to_dict()
            outlook = result.get("outlook") or {}
            alerts = (outlook.get("alerts") or {}).get("summary") or {}
            events = result.get("events") or []
            errors = list(result.get("errors") or [])
            critical = int(alerts.get("critical") or 0)
            warning = int(alerts.get("warning") or 0)
            info = int(alerts.get("info") or 0)
            attention = 5 * critical + 3 * warning + info
            last = bars.iloc[-1]
            document = {
                "security_id": security_id,
                "name": security.get("name") or loaded.get("security_name"),
                "as_of_date": as_of, "bar_date": loaded["bar_date"],
                "bar_time": loaded["bar_time"], "timeframe": "60min",
                "status": "completed" if result.get("status") == "completed" else
                          "partial" if result.get("status") == "partial" else "unavailable",
                "bias": outlook.get("bias"), "stage_hypothesis": outlook.get("stage_hypothesis"),
                "evidence_strength": outlook.get("evidence_strength"),
                "validation_status": outlook.get("validation_status"),
                "probability": None,
                "alerts": {"critical": critical, "warning": warning, "info": info},
                "attention_score": round(attention, 6),
                "errors": errors[:5],
                "error": (errors[0] if result.get("status") == "unavailable" else None),
                "event_count": len(events),
                "latest_events": [
                    {key: event.get(key) for key in
                     ("observed_on", "confirmed_on", "kind", "direction", "status")}
                    for event in events[-5:]
                ],
                "last_close": float(last["close"]), "coverage": loaded.get("coverage"),
                "snapshot_id": loaded.get("snapshot_id"),
                "snapshot_kind": loaded.get("snapshot_kind"),
                "effective_start": loaded.get("effective_start"),
                "effective_end": loaded.get("effective_end"),
                "bar_count": len(bars), "run_id": run_id,
                "parameter_version": self.parameters.version,
                "parameter_hash": self.parameters.hash, "code_version": self.code_version,
                "environment": "dev", "production_eligible": False,
            }
            self.repository.save_scan(json_value(document), timeframe="60min")
            return {"status": document["status"], "security_id": security_id,
                    "bar_date": document["bar_date"], "bar_time": document["bar_time"]}
        except (InputUnavailable, ValueError, KeyError) as exc:
            document = {"security_id": security_id, "name": security.get("name"),
                        "as_of_date": as_of, "timeframe": "60min", "status": "unavailable",
                        "run_id": run_id, "error_type": type(exc).__name__, "error": str(exc),
                        "environment": "dev", "production_eligible": False}
            self.repository.save_scan(document, timeframe="60min")
            return {"status": "unavailable", "security_id": security_id, "error": str(exc)}
        except Exception as exc:
            document = {"security_id": security_id, "name": security.get("name"),
                        "as_of_date": as_of, "timeframe": "60min", "status": "failed",
                        "run_id": run_id, "error_type": type(exc).__name__, "error": str(exc),
                        "environment": "dev", "production_eligible": False}
            self.repository.save_scan(document, timeframe="60min")
            return {"status": "failed", "security_id": security_id,
                    "error_type": type(exc).__name__, "error": str(exc)}

    # ------------------------------------------------------------------ schedule
    def run_if_due(self, timeframe: str = "day") -> dict[str, Any]:
        """Run after the matching full-market collection finished, once per as-of."""
        if timeframe not in TIMEFRAMES:
            raise ValueError("timeframe must be day or 60min")
        active = self.repository.active_run(timeframe=timeframe)
        if active is not None:
            return {"status": "skipped", "reason": "another scan is still running",
                    "run_id": active.get("run_id")}
        try:
            as_of = (self.latest_raw_date() if timeframe == "day"
                     else self.latest_intraday_date())
        except ValueError as exc:
            return {"status": "skipped", "reason": str(exc)}
        latest = self.repository.recent_runs(1, timeframe=timeframe)
        if (latest and latest[0].get("as_of_date") == as_of
                and latest[0].get("status") in ("completed", "partial")):
            return {"status": "skipped", "reason": "today's scan already finished",
                    "run_id": latest[0].get("run_id"), "as_of_date": as_of,
                    "timeframe": timeframe}
        period = "day" if timeframe == "day" else "60min"
        collection = next(self.db.market_data_tasks.find(
            {"parameters.period": period, "parameters.mode": "incremental"},
            {"_id": 0, "status": 1, "parameters": 1, "finished_at": 1},
            max_time_ms=30000).sort("created_at", -1).limit(1), None)
        if not collection:
            return {"status": "skipped", "reason": f"no {period} collection task found",
                    "as_of_date": as_of, "timeframe": timeframe}
        parameters = collection.get("parameters") or {}
        if parameters.get("scope") != "all" and len(parameters.get("securities") or []) < 1000:
            return {"status": "skipped",
                    "reason": f"latest {period} task is not a full-market collection",
                    "as_of_date": as_of, "timeframe": timeframe}
        if collection.get("status") not in ("completed", "partial"):
            return {"status": "skipped", "reason": f"{period} collection not terminal",
                    "task_status": collection.get("status"), "as_of_date": as_of,
                    "timeframe": timeframe}
        if parameters.get("end_date", "") < as_of:
            return {"status": "skipped", "reason": f"{period} collection does not cover latest bar",
                    "as_of_date": as_of, "timeframe": timeframe}
        if as_of < parameters.get("end_date", ""):
            return {"status": "skipped", "reason": "latest stored bar is older than the collection end",
                    "as_of_date": as_of, "collection_end": parameters.get("end_date"),
                    "timeframe": timeframe}
        return self.run(as_of_date=as_of, timeframe=timeframe)
