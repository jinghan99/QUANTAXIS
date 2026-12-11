"""Bounded JSON endpoints for VPA research; pages live in the unified frontend."""
from __future__ import annotations

import asyncio
import json
from functools import partial
from typing import Any

from pymongo.errors import PyMongoError
from tornado.web import RequestHandler


def chart_http_status(result: dict) -> int:
    """K 线接口的 HTTP 状态。

    有 K 线但分析不可用属于“请求成功、分析降级”：返回 200 + 业务状态
    `unavailable`，避免浏览器把可用数据记成网络错误；完全没有 K 线才返回 422。
    """
    if not isinstance(result, dict):
        return 200
    if result.get("status") != "unavailable":
        return 200
    return 200 if result.get("bars") else 422


class VPAHandler(RequestHandler):
    def initialize(self, service: Any, discovery: Any = None,
                   scanner: Any = None) -> None:
        self.service = service
        self.discovery = discovery
        self.scanner = scanner

    def set_default_headers(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    async def call(self, function, *args):
        return await asyncio.get_running_loop().run_in_executor(self.service.http_executor, function, *args)

    def body(self) -> dict[str, Any]:
        def invalid_constant(value: str) -> None:
            raise ValueError("Nonfinite JSON number: " + value)
        result = json.loads(self.request.body.decode("utf-8"), parse_constant=invalid_constant)
        if not isinstance(result, dict):
            raise ValueError("JSON object required")
        return result

    async def get(self, action: str, run_id: str | None = None, detail: str | None = None) -> None:
        try:
            if action == "defaults":
                result = await self.call(self.service.defaults)
            elif action == "securities":
                result = {"items": await self.call(self.service.inputs.securities,
                                                   self.get_argument("q", ""), int(self.get_argument("limit", "30")))}
            elif action == "hot":
                if self.discovery is None:
                    self.set_status(503)
                    result = {"status": "unavailable", "error": "Hot security source is not mounted"}
                else:
                    result = await self.call(self.discovery.hot_securities,
                                             int(self.get_argument("limit", "10")),
                                             int(self.get_argument("window_days", "90")))
            elif action == "scans":
                if self.scanner is None:
                    self.set_status(503)
                    result = {"status": "unavailable", "error": "Daily scan is not mounted"}
                else:
                    limit = int(self.get_argument("limit", "20"))
                    timeframe = self.get_argument("timeframe", "day")
                    security = self.get_argument("security", "")
                    if security:
                        result = {"items": await self.call(
                            self.scanner.repository.scans_for, security, limit, timeframe)}
                    elif run_id == "latest":
                        result = {"items": await self.call(
                            self.scanner.repository.latest_scans, limit,
                            self.get_argument("as_of", None) or None,
                            self.get_argument("status", None) or None,
                            self.get_argument("sort", "attention"), timeframe)}
                    elif run_id:
                        run = await self.call(self.scanner.repository.get_run, run_id)
                        if run is None:
                            self.set_status(404)
                            result = {"status": "unavailable", "error": "Scan run not found"}
                        else:
                            result = run
                    else:
                        result = {"items": await self.call(
                            self.scanner.repository.recent_runs, limit, timeframe)}
            elif action == "runs" and run_id:
                run = await self.call(self.service.repository.get, run_id)
                if run is None:
                    self.set_status(404)
                    result = {"status": "unavailable", "error": "Research run not found"}
                elif detail in ("events", "trades"):
                    result = {"run_id": run_id, "items": await self.call(self.service.repository.rows,
                        run_id, detail, int(self.get_argument("offset", "0")), int(self.get_argument("limit", "100")))}
                elif detail == "export":
                    self.set_header("Content-Disposition", f'attachment; filename="vpa-{run_id}.json"')
                    result = run
                else:
                    result = run
            elif action == "runs" and run_id is None:
                result = {"items": await self.call(self.service.repository.recent)}
            else:
                self.set_status(404)
                result = {"status": "unsupported", "error": "Unknown VPA endpoint"}
            self.write(result)
        except Exception as exc:
            self._error(exc)

    async def post(self, action: str, run_id: str | None = None, detail: str | None = None) -> None:
        try:
            if action in ("preflight", "chart", "analysis", "analyze", "replay") and run_id is None:
                payload = self.body()
                if action in ("analyze", "replay"):
                    payload["kind"] = action
                    result = await self.call(self.service.submit, payload)
                    self.set_status(202 if result["status"] in ("queued", "running") else 200)
                else:
                    if action == "analysis":
                        function = self.service.chart_analysis
                    elif action == "chart":
                        include_analysis = payload.pop("include_analysis", True)
                        if not isinstance(include_analysis, bool):
                            raise ValueError("include_analysis must be a boolean")
                        function = partial(self.service.chart, include_analysis=include_analysis)
                    else:
                        function = self.service.preflight
                    result = await self.call(function, payload)
                    status = chart_http_status(result)
                    if status != 200:
                        self.set_status(status)
            elif action == "runs" and run_id is None:
                result = await self.call(self.service.submit, self.body())
                self.set_status(202 if result["status"] in ("queued", "running") else 200)
            elif action == "runs" and run_id and detail == "cancel":
                result = await self.call(self.service.cancel, run_id)
                if result is None:
                    self.set_status(404)
                    result = {"status": "unavailable", "error": "Research run not found"}
            elif action == "references" and run_id is None:
                result = await self.call(self.service.import_reference, self.body())
            elif action == "views" and run_id is None:
                if self.discovery is None:
                    self.set_status(503)
                    result = {"status": "unavailable", "error": "View history is not mounted"}
                else:
                    result = await self.call(self.discovery.record_view,
                                             self.body().get("security_id"))
            elif action == "scans" and run_id is None:
                if self.scanner is None:
                    self.set_status(503)
                    result = {"status": "unavailable", "error": "Daily scan is not mounted"}
                else:
                    payload = self.body()
                    unknown = set(payload) - {"as_of_date", "securities", "limit", "timeframe"}
                    if unknown:
                        raise ValueError("Unknown scan request fields: " + ", ".join(sorted(unknown)))
                    loop = asyncio.get_running_loop()
                    scan_id = await loop.run_in_executor(
                        self.service.http_executor,
                        lambda: self.scanner.start(
                            as_of_date=payload.get("as_of_date"),
                            securities=payload.get("securities"),
                            limit=payload.get("limit"),
                            timeframe=payload.get("timeframe", "day")))
                    self.set_status(202)
                    result = {"status": "queued", "run_id": scan_id,
                              "timeframe": payload.get("timeframe", "day")}
            else:
                self.set_status(405)
                result = {"status": "failed", "error": "Unsupported POST action"}
            self.write(result)
        except Exception as exc:
            self._error(exc)

    def _error(self, exc: Exception) -> None:
        if isinstance(exc, self.service.input_errors):
            status, state = 422, exc.status
        elif isinstance(exc, PyMongoError):
            status, state = 503, "unavailable"
        elif isinstance(exc, (ValueError, UnicodeError, KeyError)):
            status, state = 400, "failed"
        elif isinstance(exc, RuntimeError):
            status, state = 409, "failed"
        else:
            status, state = 500, "failed"
            self.log_exception(type(exc), exc, exc.__traceback__)
        self.set_status(status)
        self.finish({"status": state, "error_type": type(exc).__name__, "error": str(exc)})

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        self.finish({"status": "failed", "http_status": status_code,
                     "error": self._reason})


def vpa_routes(service: Any, discovery: Any = None, scanner: Any = None) -> list[tuple]:
    return [
        (r"/vpa/api/(defaults|securities|hot|scans|preflight|chart|analysis|analyze|replay|references|views|runs)(?:/([a-zA-Z0-9-]+)(?:/(events|trades|cancel|export))?)?/?",
         VPAHandler, {"service": service, "discovery": discovery, "scanner": scanner}),
    ]
