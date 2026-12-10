"""Agent HTTP 适配层：解析、校验、调用服务与状态映射。

不在此处访问数据库或调用模型；所有业务在 ``QAAgent.service`` 内完成。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pymongo.errors import PyMongoError
from tornado.iostream import StreamClosedError

from QUANTAXIS.QAAgent.contracts import (AgentProviderError, AgentUnavailable,
                                         AgentValidationError)
from QUANTAXIS.QAAgent.settings import PROVIDER_TYPES, SettingsError
from QUANTAXIS.QASU.agent.repository import AgentRepositoryError
from QUANTAXIS.QAWebServer.basehandles import QABaseHandler

MAX_BODY_BYTES = 64 * 1024


class AgentHandler(QABaseHandler):
    def initialize(self, service):
        self.service = service

    def set_default_headers(self):
        super().set_default_headers()
        self.set_header("Content-Type", "application/json; charset=UTF-8")
        self.set_header("Cache-Control", "no-store")

    def body(self) -> dict[str, Any]:
        raw = self.request.body or b""
        if len(raw) > MAX_BODY_BYTES:
            raise AgentValidationError("请求体过大")
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeError) as exc:
            raise AgentValidationError("请求体需为 UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise AgentValidationError("请求体需为 JSON 对象")
        return payload

    def send(self, status: int, payload: dict[str, Any]) -> None:
        if self._finished:
            return
        self.set_status(status)
        self.finish(payload)

    def fail(self, exc: Exception) -> None:
        if isinstance(exc, (AgentValidationError, SettingsError, ValueError)):
            self.send(400, {"status": "failed", "error": str(exc)})
        elif isinstance(exc, asyncio.TimeoutError):
            self.send(504, {"status": "failed", "error": "模型调用超时，请稍后重试"})
        elif isinstance(exc, (AgentUnavailable, AgentProviderError,
                              AgentRepositoryError, PyMongoError)):
            self.send(503, {"status": "unavailable", "error": str(exc)})
        else:
            self.log_exception(type(exc), exc, exc.__traceback__)
            self.send(500, {"status": "failed", "error_type": type(exc).__name__})

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        self.set_status(status_code)
        self.set_header("Content-Type", "application/json; charset=UTF-8")
        self.finish({"status": "failed", "http_status": status_code})


class AgentSettingsHandler(AgentHandler):
    async def get(self):
        try:
            payload = await asyncio.to_thread(self.service.public_settings)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {
            "status": "available",
            "settings": payload,
            "options": {
                "types": [{"value": key, "label": label}
                          for key, label in PROVIDER_TYPES.items()],
                "defaults": {
                    "temperature": 0,
                    "max_steps": 6,
                    "timeout_s": 60,
                    "ollama_base_url": "http://127.0.0.1:11434/v1",
                },
            },
        })

    async def post(self):
        try:
            payload = self.body()
            saved = await asyncio.to_thread(self.service.save_settings, payload)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", "settings": saved})


class AgentSettingsTestHandler(AgentHandler):
    async def post(self):
        try:
            payload = self.body()
            provider_id = payload.get("provider_id") or None
            if provider_id is not None and not isinstance(provider_id, str):
                raise AgentValidationError("provider_id 需为字符串")
            result = await self.service.test_connection(provider_id)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        status = 200 if result.get("status") == "available" else 503
        self.send(status, {"status": result.get("status"), **result})


class AgentHealthHandler(AgentHandler):
    async def get(self):
        try:
            payload = await asyncio.to_thread(self.service.health)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, payload)


class AgentChatHandler(AgentHandler):
    async def post(self):
        try:
            payload = self.body()
            result = await self.service.chat(
                payload.get("question"),
                as_of=payload.get("as_of"),
                security=payload.get("security"))
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, result)


class AgentStreamHandler(AgentHandler):
    """SSE：事件按 ``data: {json}\\n\\n`` 推送，最后一条为 answer 或 error。"""

    async def post(self):
        try:
            payload = self.body()
            await asyncio.wait_for(self._stream(payload), timeout=240)
        except asyncio.TimeoutError:
            self.fail(asyncio.TimeoutError())
        except (StreamClosedError, asyncio.CancelledError):
            return
        except Exception as exc:  # noqa: BLE001
            if not self._finished:
                self.fail(exc)

    async def _stream(self, payload: dict[str, Any]) -> None:
        self.set_header("Content-Type", "text/event-stream; charset=utf-8")
        self.set_header("Cache-Control", "no-cache")
        self.set_header("X-Accel-Buffering", "no")
        self.set_header("Connection", "keep-alive")
        generator = self.service.stream(
            payload.get("question"),
            as_of=payload.get("as_of"),
            security=payload.get("security"))
        try:
            async for event in generator:
                self.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n")
                await self.flush()
        finally:
            await generator.aclose()
            if not self._finished:
                self.finish()


class AgentAdviceHandler(AgentHandler):
    """确定性建议卡 + 可选模型解读；卡片的数字不来自模型。"""

    async def get(self):
        try:
            payload = await self.service.advice(
                self.get_argument("security", ""),
                self.get_argument("run_id", "") or None,
                refresh=self.get_argument("refresh", "0").lower() in ("1", "true", "yes"),
                include_replay=self.get_argument("replay", "1").lower()
                not in ("0", "false", "no"))
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, payload)


class AgentAdviceReplayHandler(AgentHandler):
    async def get(self):
        try:
            payload = await self.service.advice_replay(
                self.get_argument("security", ""),
                self.get_argument("horizon", "10"))
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, payload)


class AgentRunsHandler(AgentHandler):
    async def get(self):
        try:
            rows = await asyncio.to_thread(self.service.list_runs,
                                           self.get_argument("limit", "50"))
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", "items": rows})


class AgentRunHandler(AgentHandler):
    async def get(self):
        try:
            detail = await asyncio.to_thread(self.service.run_detail,
                                             self.get_argument("run_id", ""))
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", **detail})


def agent_routes(service) -> list[tuple]:
    options = {"service": service}
    return [
        (r"/agent/settings/?", AgentSettingsHandler, options),
        (r"/agent/settings/test/?", AgentSettingsTestHandler, options),
        (r"/agent/health/?", AgentHealthHandler, options),
        (r"/agent/chat/?", AgentChatHandler, options),
        (r"/agent/stream/?", AgentStreamHandler, options),
        (r"/agent/advice/?", AgentAdviceHandler, options),
        (r"/agent/advice/replay/?", AgentAdviceReplayHandler, options),
        (r"/agent/runs/?", AgentRunsHandler, options),
        (r"/agent/run/?", AgentRunHandler, options),
    ]
