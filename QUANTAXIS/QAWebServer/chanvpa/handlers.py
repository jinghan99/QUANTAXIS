"""ChanVPA HTTP 适配：只读分析接口，页面在统一前端 ``#/strategies/chanvpa``。

边界
----
- 只读行情/日历；不写数据库、不下单、不启动调度；
- 请求体 ≤4KB、`window_days` 250–3650、`security_id` 必须为 A 股身份；
- 计算在受控线程池执行，不阻塞 IOLoop；
- 证据不足返回 422 + 明确原因，不伪造结果。
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import date, timedelta
from typing import Any

from pymongo.errors import PyMongoError
from tornado.web import RequestHandler

from QUANTAXIS.QAData.chanvpa.bars import ChanVpaBarsError, normalize_security_id
from QUANTAXIS.QAData.vpa.contracts import InputUnavailable
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader
from QUANTAXIS.QAFetch.trading_calendar import CalendarUnavailable
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams
from QUANTAXIS.QAStrategy.chanvpa.chart import build_chart
from QUANTAXIS.QAStrategy.chanvpa.rank import (
    DEFAULT_HORIZON,
    DEFAULT_LIMIT,
    DEFAULT_LOOKBACK,
    DEFAULT_WINDOW,
    ChanVpaRanker,
    RankRequest,
)
from QUANTAXIS.QAStrategy.chanvpa.contracts import make_context
from QUANTAXIS.QAStrategy.chanvpa.insight import build_insight
from QUANTAXIS.QAStrategy.chanvpa.strategy import ChanVpaStrategy, analysis_payload

__all__ = ["ChanVpaHandler", "chanvpa_routes", "validate_request"]

MAX_BODY_BYTES = 4096
MAX_WINDOW_DAYS = 3650
HORIZONS = (1, 3, 5, 10, 20)
_AS_OF = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INPUT_ERRORS = (InputUnavailable, ChanVpaBarsError)


def validate_request(
    payload: Any, params: ChanVpaParams, *, today: date | None = None
) -> tuple[str, ChanVpaParams, date | None, bool]:
    """校验并返回 ``(security_id, params, as_of, include_insight)``。"""
    if not isinstance(payload, dict):
        raise ValueError("JSON object required")
    unknown = set(payload) - {"security_id", "as_of", "window_days", "include_insight"}
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    try:
        security_id = normalize_security_id(payload.get("security_id"))
    except ChanVpaBarsError as exc:
        raise ValueError(str(exc)) from exc
    include = payload.get("include_insight", True)
    if not isinstance(include, bool):
        raise ValueError("include_insight must be boolean")

    window = payload.get("window_days", params.analysis_window_days)
    if type(window) is not int:
        raise ValueError("window_days must be an integer")
    if not params.minimum_bars <= window <= MAX_WINDOW_DAYS:
        raise ValueError(
            f"window_days must be within {params.minimum_bars}..{MAX_WINDOW_DAYS}"
        )
    effective = params if window == params.analysis_window_days else params.replace(
        analysis_window_days=window)
    effective.validate()

    as_of_text = payload.get("as_of")
    as_of = None
    if as_of_text is not None:
        if not isinstance(as_of_text, str) or not _AS_OF.match(as_of_text):
            raise ValueError("as_of must be YYYY-MM-DD")
        as_of = date.fromisoformat(as_of_text)
        boundary = today or date.today()
        if as_of > boundary:
            raise ValueError("as_of must not be in the future")
    return security_id, effective, as_of, include


class ChanVpaHandler(RequestHandler):
    def initialize(
        self,
        database: Any,
        source: Any,
        params: ChanVpaParams,
        vpa_parameters: Any,
        executor: Any,
        code_version: str = "chanvpa-phase3",
        ranker: ChanVpaRanker | None = None,
    ) -> None:
        self.database = database
        self.source = source
        self.params = params
        self.vpa_parameters = vpa_parameters
        self.executor = executor
        self.code_version = code_version
        self.ranker = ranker

    # ------------------------------------------------------------------
    def set_default_headers(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    def body(self) -> dict[str, Any]:
        if len(self.request.body) > MAX_BODY_BYTES:
            raise ValueError("request body too large")
        if not self.request.body:
            return {}
        result = json.loads(self.request.body.decode("utf-8"))
        if not isinstance(result, dict):
            raise ValueError("JSON object required")
        return result

    async def get(self, action: str) -> None:
        try:
            if action == "defaults":
                self.write(await asyncio.get_running_loop().run_in_executor(
                    self.executor, self._defaults))
                return
            if action == "rank":
                request = self._rank_request(self.get_arguments_map())
                self.write(await asyncio.get_running_loop().run_in_executor(
                    self.executor, self._rank, request, False))
                return
            self.set_status(405)
            self.write({"status": "failed", "error": "Unsupported GET action"})
        except Exception as exc:  # noqa: BLE001 - 统一映射为显式状态
            self._error(exc)

    async def post(self, action: str) -> None:
        try:
            payload = self.body()
            if action == "analyze":
                result = await asyncio.get_running_loop().run_in_executor(
                    self.executor, self._analyze, payload)
                self.write(result)
                return
            if action == "rank":
                request = self._rank_request(payload)
                self.write(await asyncio.get_running_loop().run_in_executor(
                    self.executor, self._rank, request, True))
                return
            self.set_status(405)
            self.write({"status": "failed", "error": "Unsupported POST action"})
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    # ------------------------------------------------------------------
    def get_arguments_map(self) -> dict[str, str]:
        return {key: self.get_argument(key) for key in self.request.arguments}

    @staticmethod
    def _as_bool(value: Any, default: bool) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in ("0", "false", "no", "off", "")

    def _rank_request(self, payload: dict[str, Any]) -> RankRequest:
        def _int(name: str, default: int) -> int:
            value = payload.get(name, default)
            if isinstance(value, bool) or not isinstance(value, (int, str)):
                raise ValueError(f"{name} 必须为整数")
            return int(value)

        request = RankRequest(
            scope=str(payload.get("scope", "sh")),
            horizon=_int("horizon", DEFAULT_HORIZON),
            window=_int("window", DEFAULT_WINDOW),
            exclude_st=self._as_bool(payload.get("exclude_st"), True),
            lookback_days=_int("lookback_days", DEFAULT_LOOKBACK),
            limit=_int("limit", DEFAULT_LIMIT),
            ranking=str(payload.get("ranking", "b2_probability")),
        )
        return request.validate()

    def _rank(self, request: RankRequest, force: bool) -> dict[str, Any]:
        if self.ranker is None:
            raise RuntimeError("rank scanner is not mounted")
        return self.ranker.request(request, force=force)

    def _latest_complete(self) -> date | None:
        try:
            loader = DailyBarLoader(collection=self.database.stock_day)
            return date.fromisoformat(loader.latest_complete_trade_date())
        except Exception:  # noqa: BLE001 - 仅用于展示“是否今日”，不阻断分析
            return None

    def _defaults(self) -> dict[str, Any]:
        latest = self._latest_complete()
        return {
            "security_id": "SH:600000",
            "window_days": self.params.analysis_window_days,
            "min_window_days": self.params.minimum_bars,
            "max_window_days": MAX_WINDOW_DAYS,
            "params_version": self.params.version,
            "params_hash": self.params.params_hash(),
            "horizons": list(HORIZONS),
            "price_basis": "qfq",
            "volume_unit": "shares",
            "latest_complete_date": latest.isoformat() if latest else None,
            "code_version": self.code_version,
        }

    def _analyze(self, payload: dict[str, Any]) -> dict[str, Any]:
        security_id, params, as_of, include_insight = validate_request(payload, self.params)
        latest = self._latest_complete()
        end = as_of or latest or date.today()
        start = end - timedelta(days=params.analysis_window_days)
        if start >= end:
            raise ValueError("analysis window is empty")

        loaded = self.source.load(security_id, start.isoformat(), end.isoformat())
        context = make_context(loaded, code_version=self.code_version)
        analysis = ChanVpaStrategy(
            params=params,
            vpa_parameters=self.vpa_parameters,
            code_version=self.code_version,
        ).analyze(loaded, context)
        result = analysis_payload(analysis)
        result["chart"] = build_chart(analysis)
        if include_insight:
            result["insight"] = build_insight(analysis, latest_complete_date=latest)
        result["request"] = {
            "security_id": security_id,
            "as_of": end.isoformat(),
            "window_days": params.analysis_window_days,
            "analysis_window_days": params.analysis_window_days,
        }
        return result

    # ------------------------------------------------------------------
    def _error(self, exc: Exception) -> None:
        if isinstance(exc, _INPUT_ERRORS):
            status, state = 422, getattr(exc, "status", "unavailable")
        elif isinstance(exc, CalendarUnavailable):
            status, state = 422, "unsupported"
        elif isinstance(exc, PyMongoError):
            status, state = 503, "unavailable"
        elif isinstance(exc, (ValueError, UnicodeError, KeyError)):
            status, state = 400, "failed"
        else:
            status, state = 500, "failed"
            self.log_exception(type(exc), exc, exc.__traceback__)
        self.set_status(status)
        self.finish({"status": state, "error_type": type(exc).__name__, "error": str(exc)})

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        self.finish({"status": "failed", "http_status": status_code, "error": self._reason})


def chanvpa_routes(
    database: Any,
    source: Any,
    params: ChanVpaParams,
    vpa_parameters: Any,
    executor: Any,
    code_version: str = "chanvpa-phase3",
    ranker: ChanVpaRanker | None = None,
) -> list[tuple]:
    return [
        (
            r"/chanvpa/api/(defaults|analyze|rank)/?",
            ChanVpaHandler,
            {
                "database": database,
                "source": source,
                "params": params,
                "vpa_parameters": vpa_parameters,
                "executor": executor,
                "code_version": code_version,
                "ranker": ranker,
            },
        ),
    ]
