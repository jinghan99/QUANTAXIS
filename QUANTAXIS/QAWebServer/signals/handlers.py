"""信号消息中心 HTTP 端点（``/signals/*``）。

- ``GET  /signals/messages``  消息列表 + 未读数 + 最近投递回执
- ``GET  /signals/settings``  当前设置 + 开关目录 + 范围计数
- ``POST /signals/settings``  保存设置（未知字段/非法值返回 400）
- ``POST /signals/refresh``   立即收集并投递（``dry_run`` 只预览不写库）
- ``POST /signals/read``      标记已读（单条或全部）

Handler 只做解析、校验与错误映射；收集在 ``QAStrategy.signals``，写入在
``QASU.signals.repository``，读取在 ``QAFetch.signals.inputs``。
"""
from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pymongo.errors import PyMongoError

from QUANTAXIS.QAStrategy.signals.contracts import SignalSettingsError
from QUANTAXIS.QASU.signals.repository import SignalRepositoryError
from QUANTAXIS.QAWebServer.basehandles import QABaseHandler

EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-signals")
REFRESH_TIMEOUT = 240


class SignalsHandler(QABaseHandler):
    def initialize(self, service, repository, inputs=None):
        self.service = service
        self.repository = repository
        self.inputs = inputs

    def set_default_headers(self):
        super().set_default_headers()
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    async def run_blocking(self, function, *args, timeout: float = 30.0, **kwargs):
        return await asyncio.wait_for(
            asyncio.get_running_loop().run_in_executor(
                EXECUTOR, lambda: function(*args, **kwargs)),
            timeout=timeout,
        )

    def body(self) -> dict[str, Any]:
        raw = self.request.body or b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeError) as exc:
            raise ValueError("请求体需为 UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("请求体需为 JSON 对象")
        return payload

    def send(self, status: int, payload: dict[str, Any]) -> None:
        if self._finished:
            return
        self.set_status(status)
        self.finish(payload)

    def fail(self, exc: Exception) -> None:
        if isinstance(exc, (ValueError, SignalSettingsError)):
            self.send(400, {"status": "failed", "error": str(exc)})
        elif isinstance(exc, asyncio.TimeoutError):
            self.send(504, {"status": "failed",
                            "error": "信号收集超时；可稍后重试或缩小投递范围"})
        elif isinstance(exc, (SignalRepositoryError, PyMongoError)):
            self.send(503, {"status": "unavailable", "error": str(exc)})
        else:
            from QUANTAXIS.QAStrategy.signals.service import SignalUnavailable

            if isinstance(exc, SignalUnavailable):
                self.send(503, {"status": "unavailable", "error": str(exc)})
            else:
                self.log_exception(type(exc), exc, exc.__traceback__)
                self.send(500, {"status": "failed", "error_type": type(exc).__name__})

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        self.finish({"status": "failed", "http_status": status_code, "error": self._reason})


class SignalMessagesHandler(SignalsHandler):
    async def get(self):
        try:
            limit = int(self.get_argument("limit", "20"))
            offset = int(self.get_argument("offset", "0"))
        except ValueError:
            self.send(400, {"status": "failed", "error": "limit/offset 需为整数"})
            return
        channel = (self.get_argument("channel", "all") or "all").strip()
        scope = (self.get_argument("scope", "all") or "all").strip()
        severity_min = (self.get_argument("severity_min", "info") or "info").strip()
        unread = self.get_argument("unread", "0") in ("1", "true", "yes")
        try:
            settings = await self.run_blocking(self.repository.settings)
            # 关闭的渠道/类型/范围同样不显示（历史消息保留在库中）；
            # 请求只能收紧严重度，不能放宽设置。
            from QUANTAXIS.QAStrategy.signals.contracts import (
                SEVERITY_ORDER, enabled_scopes, enabled_signal_pairs)

            effective_min = severity_min
            configured = str(settings.get("severity_min") or "info")
            if (effective_min not in SEVERITY_ORDER
                    or SEVERITY_ORDER[configured] > SEVERITY_ORDER[effective_min]):
                effective_min = configured
            pairs = enabled_signal_pairs(settings)
            scopes = enabled_scopes(settings)
            listing = await self.run_blocking(
                self.repository.list_messages, limit=limit, offset=offset,
                channel=channel, scope=scope, unread=unread,
                severity_min=effective_min, types=pairs, scopes=scopes)
            summary = await self.run_blocking(
                self.repository.summary, severity_min=effective_min,
                types=pairs, scopes=scopes)
            latest = await self.run_blocking(self.repository.latest_delivery)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", "environment": self.repository.environment,
                        "display_filter": {"severity_min": effective_min,
                                           "types": len(pairs), "scopes": scopes},
                        **listing, "summary": summary, "latest_delivery": latest})


class SignalSettingsHandler(SignalsHandler):
    async def get(self):
        try:
            settings = await self.run_blocking(self.repository.settings)
            options = self.repository.catalog()
            scope_counts = await self.run_blocking(self._scope_counts)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", "environment": self.repository.environment,
                        "settings": settings, "options": options,
                        "scope_counts": scope_counts})

    def _scope_counts(self) -> dict[str, Any]:
        if self.inputs is None:
            return {"position": 0, "watchlist": 0, "other": None}
        positions, notes = self.inputs.positions()
        watchlist = self.inputs.watchlist()
        vpa = self.inputs.vpa_summary()
        funnel = self.inputs.funnel_summary()
        return {
            "position": len(positions),
            "watchlist": len(watchlist),
            "other": {
                "vpa_as_of": vpa.get("as_of"),
                "vpa_directional": vpa.get("bullish", 0) + vpa.get("bearish", 0),
                "funnel_as_of": (funnel or {}).get("as_of"),
                "funnel_candidates": (funnel or {}).get("candidates", 0),
                "note": "「其他」只覆盖已保存的全市场扫描信号，不在请求时重算全市场",
            },
            "notes": notes,
        }

    async def post(self):
        try:
            payload = self.body()
            settings = await self.run_blocking(
                self.repository.save_settings, payload)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "saved", "environment": self.repository.environment,
                        "settings": settings})


class SignalRefreshHandler(SignalsHandler):
    async def post(self):
        try:
            payload = self.body()
        except ValueError as exc:
            self.send(400, {"status": "failed", "error": str(exc)})
            return
        unknown = set(payload) - {"trigger", "scopes", "dry_run"}
        if unknown:
            self.send(400, {"status": "failed",
                            "error": f"未知字段：{', '.join(sorted(unknown))}"})
            return
        trigger = str(payload.get("trigger") or "manual")
        if trigger not in ("manual", "schedule"):
            self.send(400, {"status": "failed", "error": "trigger 可选 manual/schedule"})
            return
        scopes = payload.get("scopes")
        if scopes is not None and not isinstance(scopes, list):
            self.send(400, {"status": "failed", "error": "scopes 需为数组或省略"})
            return
        dry_run = bool(payload.get("dry_run") or False)
        try:
            receipt = await self.run_blocking(
                self.service.deliver, trigger=trigger, scopes=scopes,
                dry_run=dry_run, timeout=REFRESH_TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200 if receipt["status"] != "failed" else 503, receipt)


class SignalReadHandler(SignalsHandler):
    async def post(self):
        try:
            payload = self.body()
        except ValueError as exc:
            self.send(400, {"status": "failed", "error": str(exc)})
            return
        unknown = set(payload) - {"message_ids", "all"}
        if unknown:
            self.send(400, {"status": "failed",
                            "error": f"未知字段：{', '.join(sorted(unknown))}"})
            return
        try:
            if payload.get("all"):
                updated = await self.run_blocking(self.repository.mark_all_read)
            else:
                ids = payload.get("message_ids")
                if not isinstance(ids, list) or not ids:
                    self.send(400, {"status": "failed", "error": "需提供 message_ids 或 all=true"})
                    return
                updated = await self.run_blocking(self.repository.mark_read, ids)
        except Exception as exc:  # noqa: BLE001
            self.fail(exc)
            return
        self.send(200, {"status": "available", "updated": updated})


def signal_routes(service, repository, inputs=None) -> list[tuple]:
    options = {"service": service, "repository": repository, "inputs": inputs}
    return [
        (r"/signals/messages/?", SignalMessagesHandler, options),
        (r"/signals/settings/?", SignalSettingsHandler, options),
        (r"/signals/refresh/?", SignalRefreshHandler, options),
        (r"/signals/read/?", SignalReadHandler, options),
    ]
