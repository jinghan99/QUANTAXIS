"""Dragon strategy HTTP adapter (read-only research; never places orders).

Routes are mounted on the main backend under ``/dragon/api/``. Scans run in a
bounded thread pool; the request only returns a ``run_id``. All payloads carry
an explicit ``status`` and never fake a successful empty result.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date
from typing import Any, Optional
from uuid import uuid4

try:
    from pymongo.errors import PyMongoError
except Exception:  # pragma: no cover - handler tests may run without pymongo
    class PyMongoError(Exception):
        """Fallback marker when pymongo is not installed."""
from tornado.web import RequestHandler

LOGGER = logging.getLogger(__name__)

from QUANTAXIS.QAData.dragon.bars import normalize_security_id
from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource
from QUANTAXIS.QASU.dragon.repository import DragonRepository
from QUANTAXIS.QAStrategy.dragon.contracts import (DragonInputError, DragonUnavailable,
                                                  ScanRequest)
from QUANTAXIS.QAStrategy.dragon.insight import build_insight
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

__all__ = ["DragonHandler", "dragon_routes"]

MAX_BODY_BYTES = 4096
_AS_OF = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DragonHandler(RequestHandler):
    def initialize(self, database: Any, source: DragonInputSource,
                   repository: DragonRepository, parameters: DragonParameters,
                   scanner: DragonScanner, executor: Any) -> None:
        self.database = database
        self.source = source
        self.repository = repository
        self.parameters = parameters
        self.scanner = scanner
        self.executor = executor

    def set_default_headers(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    # ------------------------------------------------------------------ utils
    def _payload(self, status: int, body: dict[str, Any]) -> None:
        self.set_status(status)
        self.finish(body)

    def _body(self) -> dict[str, Any]:
        if len(self.request.body) > MAX_BODY_BYTES:
            raise DragonInputError("请求体过大")
        if not self.request.body:
            return {}
        value = json.loads(self.request.body.decode("utf-8"))
        if not isinstance(value, dict):
            raise DragonInputError("请求体必须是 JSON object")
        return value

    def _as_of(self, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        if not isinstance(value, str) or not _AS_OF.match(value):
            raise DragonInputError("as_of 必须为 YYYY-MM-DD")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise DragonInputError("as_of 不是有效日期") from exc
        if parsed > date.today():
            raise DragonInputError("as_of 不得晚于今天")
        return value

    # ------------------------------------------------------------------ GET
    async def get(self, *args: str) -> None:
        path = self.request.path.rstrip("/")
        try:
            if path == "/dragon/api/defaults":
                self._defaults()
            elif path == "/dragon/api/runs":
                self._runs()
            elif path == "/dragon/api/history":
                self._history()
            elif path == "/dragon/api/insight":
                await self._insight()
            elif path.startswith("/dragon/api/scans/") and path.endswith("/candidates"):
                run_id = args[0] if args else path.split("/")[-2]
                self._candidates(run_id)
            elif path.startswith("/dragon/api/scans/"):
                run_id = args[0] if args else path.rsplit("/", 1)[-1]
                self._run(run_id)
            elif path.startswith("/dragon/api/securities/"):
                security_id = args[0] if args else path.rsplit("/", 1)[-1]
                self._security(security_id)
            else:
                self._payload(404, {"status": "not_found", "error": "未知 Dragon 接口"})
        except DragonInputError as exc:
            self._payload(400, {"status": "error", "error": str(exc)})
        except ValueError as exc:
            self._payload(400, {"status": "error", "error": str(exc)})
        except DragonUnavailable as exc:
            self._payload(422, {"status": "unavailable", "error": str(exc)})
        except PyMongoError as exc:
            self._payload(503, {"status": "failed", "error_type": type(exc).__name__})
        except Exception as exc:  # noqa: BLE001 - expose only the type
            self._payload(500, {"status": "failed", "error_type": type(exc).__name__})

    def _defaults(self) -> None:
        self._payload(200, {
            "status": "available",
            "strategy_id": "dragon",
            "as_of": self.source.latest_trade_date(),
            "parameters": self.parameters.to_dict(),
            "parameters_hash": self.parameters.params_hash(),
            "coverage": self.source.coverage(),
            "unavailable": [
                {"field": "turnover", "label": "换手率", "reason": "缺少流通股本口径"},
                {"field": "float_mv", "label": "流通市值", "reason": "缺少流通股本口径"},
                {"field": "intraday", "label": "分时信号", "reason": "当前未采集分时快照"},
                {"field": "lhb", "label": "龙虎榜", "reason": "覆盖未确认，首批未启用"},
                {"field": "news", "label": "资讯刺激", "reason": "当前无资讯源"},
            ],
            "methodology": [
                "只读研究：不接交易网关、不下单、不初始化账户",
                "龙头评分 D1–D13；顶部 T1–T9；第二春 S1–S10",
                "板块成员优先 funnel_board_memberships（PIT），否则退回 stock_block 并标 pit=false",
            ],
        })

    def _runs(self) -> None:
        limit = self.get_query_argument("limit", "20")
        try:
            limit_value = int(limit)
        except ValueError as exc:
            raise DragonInputError("limit 必须为整数") from exc
        self._payload(200, {"status": "available",
                            "items": self.repository.list_runs(limit_value)})

    def _history(self) -> None:
        raw_limit = self.get_query_argument("limit", "30")
        raw_top = self.get_query_argument("top", "10")
        try:
            limit = int(raw_limit)
            top = int(raw_top)
        except ValueError as exc:
            raise DragonInputError("limit/top 必须为整数") from exc
        if not 1 <= limit <= 250:
            raise DragonInputError("limit 必须在 1..250")
        if not 0 <= top <= 50:
            raise DragonInputError("top 必须在 0..50")
        self._payload(200, {"status": "available",
                            "items": self.repository.history(limit, top=top)})

    def _run(self, run_id: str) -> None:
        row = self.repository.get_run(run_id)
        if row is None:
            self._payload(404, {"status": "not_found", "error": "run 不存在"})
            return
        self._payload(200, {"status": row.get("status") or "unknown", "run": row})

    def _candidates(self, run_id: str) -> None:
        row = self.repository.get_run(run_id)
        if row is None:
            self._payload(404, {"status": "not_found", "error": "run 不存在"})
            return
        limit = self.get_query_argument("limit", "500")
        try:
            limit_value = int(limit)
        except ValueError as exc:
            raise DragonInputError("limit 必须为整数") from exc
        self._payload(200, {
            "status": row.get("status") or "unknown",
            "run": row,
            "items": self.repository.candidates(run_id, limit_value),
            "events": self.repository.events(run_id, limit_value),
            "filtered": row.get("filtered") or [],
        })

    async def _insight(self) -> None:
        security_id = self.get_query_argument("security_id", "")
        if not security_id:
            raise DragonInputError("security_id 必填")
        security_id = normalize_security_id(security_id)
        as_of = self._as_of(self.get_query_argument("as_of", None))
        name = self.get_query_argument("name", None)
        board_name = self.get_query_argument("board_name", None)
        end = as_of or self.source.latest_trade_date()
        if not end:
            raise DragonUnavailable("无可用交易日")
        start = f"{date.fromisoformat(end).year - 2}-01-01"
        run_id = self.get_query_argument("run_id", None)
        buy_dates = None
        sell_dates = None
        if run_id:
            run = self.repository.get_run(run_id)
            if run is None:
                raise DragonInputError("run 不存在")
            events = self.repository.events(run_id, 2000)
            buy_dates = sorted({event["event_date"] for event in events
                                if event.get("security_id") == security_id
                                and event.get("event_type") in
                                ("leader_first", "second_wave_trigger")})
            sell_dates = sorted({event["event_date"] for event in events
                                 if event.get("security_id") == security_id
                                 and event.get("event_type") == "top_risk"})
            if not buy_dates:
                buy_dates = None
                sell_dates = None

        def compute() -> dict:
            bars, coverage = self.source.load_bars([security_id], start, end, adjust="qfq")
            if not bars:
                bars, coverage = self.source.load_bars([security_id], start, end, adjust="raw")
            values = bars.get(security_id) or []
            if not values:
                raise DragonUnavailable(f"{security_id} 无可用日线")
            payload = build_insight(
                security_id, values, name=name, board_name=board_name,
                as_of=end, parameters=self.parameters,
                buy_dates=buy_dates, sell_dates=sell_dates)
            payload["coverage"] = coverage
            payload["run_id"] = run_id
            return payload

        try:
            payload = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(self.executor, compute),
                timeout=45,
            )
        except asyncio.TimeoutError as exc:
            raise DragonUnavailable("洞察计算超时，请缩小窗口或稍后重试") from exc
        self._payload(200, payload)

    def _security(self, security_id: str) -> None:
        security_id = normalize_security_id(security_id)
        as_of = self._as_of(self.get_query_argument("as_of", None)) or self.source.latest_trade_date()
        if not as_of:
            raise DragonUnavailable("无可用交易日")
        start = f"{date.fromisoformat(as_of).year - 2}-01-01"
        bars, coverage = self.source.load_bars([security_id], start, as_of, adjust="raw")
        values = bars.get(security_id) or []
        self._payload(200, {
            "status": "available" if values else "unavailable",
            "security_id": security_id,
            "as_of": as_of,
            "bar_count": len(values),
            "last_close": values[-1].close if values else None,
            "last_date": values[-1].date if values else None,
            "coverage": coverage,
        })

    # ------------------------------------------------------------------ POST
    def post(self) -> None:
        path = self.request.path.rstrip("/")
        try:
            if path != "/dragon/api/scans":
                self._payload(404, {"status": "not_found", "error": "未知 Dragon 接口"})
                return
            body = self._body()
            unknown = set(body) - {"scope", "securities", "as_of", "board_limit",
                                   "max_candidates"}
            if unknown:
                raise DragonInputError(f"未知字段: {sorted(unknown)}")
            scope = body.get("scope", "all")
            securities = body.get("securities") or ()
            if not isinstance(securities, (list, tuple)):
                raise DragonInputError("securities 必须为数组")
            try:
                board_limit = int(body.get("board_limit", self.parameters.board_limit))
                max_candidates = int(body.get("max_candidates", self.parameters.max_candidates))
            except (TypeError, ValueError) as exc:
                raise DragonInputError("board_limit/max_candidates 必须为整数") from exc
            request = ScanRequest(
                scope=scope,
                securities=tuple(securities),
                as_of=self._as_of(body.get("as_of")),
                board_limit=board_limit,
                max_candidates=max_candidates,
            )
            run_id = uuid4().hex
            task = {
                "run_id": run_id,
                "status": "queued",
                "phase": "queued",
                "scope": request.scope,
                "as_of": request.as_of,
                "parameters_hash": self.parameters.params_hash(),
                "candidate_count": 0,
                "event_count": 0,
                "diagnostics": [],
            }
            _, created = self.repository.create_run(task)
            if not created:
                raise DragonInputError("run_id 冲突，请重试")
            future = self.executor.submit(self._run_scan, run_id, request)
            future.add_done_callback(_log_scan_future)
            self._payload(202, {"status": "queued", "run_id": run_id,
                                "run": self.repository.get_run(run_id)})
        except DragonInputError as exc:
            self._payload(400, {"status": "error", "error": str(exc)})
        except ValueError as exc:
            self._payload(400, {"status": "error", "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._payload(500, {"status": "failed", "error_type": type(exc).__name__})

    def _run_scan(self, run_id: str, request: ScanRequest) -> None:
        try:
            self.repository.update_run(run_id, {"status": "running", "phase": "scan"})
            self.scanner.scan(request, run_id=run_id)
            self.repository.update_run(run_id, {"finished_at": _now_iso()})
        except Exception as exc:  # noqa: BLE001 - failure is recorded, not hidden
            LOGGER.exception('dragon scan run=%s failed', run_id)
            self.repository.update_run(run_id, {
                "status": "failed", "phase": "failed",
                "error_type": type(exc).__name__, "error": str(exc),
                "finished_at": _now_iso(),
            })


def _log_scan_future(future) -> None:
    # 线程池里未捕获的异常只会留在 Future 中；这里保证它一定进入日志。
    error = future.exception()
    if error is not None:
        LOGGER.error('dragon scan worker raised: %s: %s', type(error).__name__, error)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def dragon_routes(database: Any, source: DragonInputSource,
                  repository: DragonRepository, parameters: DragonParameters,
                  scanner: DragonScanner, executor: Any) -> list[tuple]:
    options = {"database": database, "source": source, "repository": repository,
               "parameters": parameters, "scanner": scanner, "executor": executor}
    return [
        (r"/dragon/api/defaults/?", DragonHandler, options),
        (r"/dragon/api/runs/?", DragonHandler, options),
        (r"/dragon/api/history/?", DragonHandler, options),
        (r"/dragon/api/insight/?", DragonHandler, options),
        (r"/dragon/api/scans/?", DragonHandler, options),
        (r"/dragon/api/scans/([A-Za-z0-9_-]+)/?$", DragonHandler, options),
        (r"/dragon/api/scans/([A-Za-z0-9_-]+)/candidates/?$", DragonHandler, options),
        (r"/dragon/api/securities/([A-Za-z0-9:_-]+)/?$", DragonHandler, options),
    ]
