"""Bounded JSON endpoints and local strategy-web assets for VPA research."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pymongo.errors import PyMongoError
from tornado.web import RequestHandler, StaticFileHandler


class VPAHandler(RequestHandler):
    def initialize(self, service: Any) -> None:
        self.service = service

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
            if action in ("preflight", "chart", "analyze", "replay") and run_id is None:
                payload = self.body()
                if action in ("analyze", "replay"):
                    payload["kind"] = action
                    result = await self.call(self.service.submit, payload)
                    self.set_status(202 if result["status"] in ("queued", "running") else 200)
                else:
                    function = self.service.preflight if action == "preflight" else self.service.chart
                    result = await self.call(function, payload)
                    if result.get("status") == "unavailable":
                        self.set_status(422)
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


class StrategyPage(RequestHandler):
    def initialize(self, page: str) -> None:
        self.page = page

    def get(self) -> None:
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header("Cache-Control", "no-store")
        self.write(Path(self.page).read_bytes())


def vpa_routes(service: Any) -> list[tuple]:
    web = Path(__file__).with_name("web")
    return [
        (r"/strategies/vpa/?", StrategyPage, {"page": str(web / "index.html")}),
        (r"/strategies/vpa/assets/(.*)", StaticFileHandler, {"path": str(web)}),
        (r"/vpa/api/(defaults|securities|preflight|chart|analyze|replay|references|runs)(?:/([a-zA-Z0-9-]+)(?:/(events|trades|cancel|export))?)?/?",
         VPAHandler, {"service": service}),
    ]
