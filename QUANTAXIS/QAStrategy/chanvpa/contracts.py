"""ChanVPA 策略层契约：运行上下文、状态枚举与输入装配。

本模块不取数、不算结构、不评分、不写库；只把“这次分析在什么时点、
基于哪份证据”固化成不可变对象，供策略编排与展示层引用。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from QUANTAXIS.QAData.vpa.contracts import Evidence, InputUnavailable, aware

__all__ = [
    "STATUSES",
    "STATUS_LABELS",
    "STRATEGY_ID",
    "ChanVpaRunContext",
    "make_context",
]

STRATEGY_ID = "chanvpa"
SHANGHAI = ZoneInfo("Asia/Shanghai")

#: 对外状态；展示层必须提供中文映射（``AGENTS.md`` 第 8 节）。
STATUSES = ("completed", "partial", "degraded", "unavailable", "unsupported", "failed")
STATUS_LABELS = {
    "completed": "已完成",
    "partial": "部分可用",
    "degraded": "降级",
    "unavailable": "不可用",
    "unsupported": "不支持",
    "failed": "失败",
}


@dataclass(frozen=True)
class ChanVpaRunContext:
    """一次分析的决策时钟与日历证据。

    与 VPA 的 ``RunContext`` 形状一致但**独立实现**：VPA 的校验写死了
    ``strategy_id == "vpa"``，直接复用会把两个策略的口径耦合在一起。
    """

    run_id: str
    environment: str
    strategy_id: str
    code_version: str
    as_of_date: date
    decision_time: datetime
    trading_dates: tuple[date, ...]
    calendar_evidence: Evidence

    def validate(self) -> None:
        for label, value in (("run_id", self.run_id),
                             ("code_version", self.code_version),
                             ("strategy_id", self.strategy_id)):
            if not isinstance(value, str) or not value.strip():
                raise InputUnavailable(f"{label}: 需要非空文本")
        if self.strategy_id != STRATEGY_ID:
            raise InputUnavailable(f"strategy_id 必须为 {STRATEGY_ID}，实际 {self.strategy_id!r}")
        if self.environment != "dev":
            raise InputUnavailable("仅支持 dev 环境的研究分析")
        if type(self.as_of_date) is not date:
            raise InputUnavailable("as_of_date 必须是 datetime.date")
        aware(self.decision_time, "decision_time")
        if self.decision_time < datetime.combine(self.as_of_date, time(15), SHANGHAI):
            raise InputUnavailable("日线在 decision_time 尚未完整收盘")

        days = self.trading_dates
        if (not isinstance(days, tuple) or not days
                or any(type(day) is not date for day in days)
                or tuple(sorted(set(days))) != days
                or days[-1] != self.as_of_date):
            raise InputUnavailable("trading_dates 必须是升序去重且以 as_of_date 结尾的交易日")

        if not isinstance(self.calendar_evidence, Evidence):
            raise InputUnavailable("calendar_evidence 必须是显式 Evidence")
        self.calendar_evidence.validate(self, "calendar_evidence")


def make_context(
    loaded: Any,
    *,
    code_version: str,
    run_id: str | None = None,
    decision_time: datetime | None = None,
) -> ChanVpaRunContext:
    """由 :class:`ChanVpaInput` 构造并校验运行上下文（不改动输入）。"""
    meta = loaded.meta
    calendar = loaded.calendar
    as_of = date.fromisoformat(str(meta["effective_end"]))
    decision = decision_time or datetime.now(SHANGHAI)
    context = ChanVpaRunContext(
        run_id=run_id or str(uuid4()),
        environment="dev",
        strategy_id=STRATEGY_ID,
        code_version=code_version,
        as_of_date=as_of,
        decision_time=decision,
        trading_dates=tuple(calendar["sessions"]),
        calendar_evidence=Evidence(
            source="project_daily_calendar",
            data_version=str(calendar["data_version"]),
            observed_through=as_of,
            available_at=calendar["available_at"],
        ),
    )
    context.validate()
    return context
