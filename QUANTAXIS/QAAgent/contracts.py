"""Agent 运行契约：身份、日期、问题校验与工具结果信封。

所有工具都必须返回 :class:`ToolResult`，状态值沿用项目既有语义：
``ok / empty / unavailable / unsupported / partial / failed``。
界面与审计据 ``status`` 明确展示降级与失败，而不是把空结果当成正常数据。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import re
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")

PROMPT_VERSION = "agent-assistant-v1"

SECURITY_PATTERN = re.compile(r"^(SH|SZ|BJ):\d{6}$")
MARKETS = ("SH", "SZ", "BJ")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

TOOL_STATUSES = ("ok", "empty", "unavailable", "unsupported", "partial", "failed")
DEGRADED_TOOL_STATUSES = ("empty", "unavailable", "unsupported", "partial", "failed")
RUN_STATUSES = ("completed", "partial", "unavailable", "failed", "cancelled")

MAX_QUESTION_CHARS = 2000
MAX_AS_OF_DRIFT_DAYS = 0


class AgentError(RuntimeError):
    """Agent 运行时错误基类。"""


class AgentValidationError(AgentError):
    """请求参数不合法（映射为 HTTP 400）。"""


class AgentUnavailable(AgentError):
    """模型或数据不可用（映射为 HTTP 503）。"""


class AgentProviderError(AgentError):
    """模型提供方调用失败。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_question(value: Any) -> str:
    if not isinstance(value, str):
        raise AgentValidationError("问题需为字符串")
    question = value.strip()
    if not question:
        raise AgentValidationError("问题不能为空")
    if len(question) > MAX_QUESTION_CHARS:
        raise AgentValidationError(f"问题过长，最多 {MAX_QUESTION_CHARS} 字")
    return question


def validate_security_id(value: Any, *, required: bool = False) -> str | None:
    if value in (None, ""):
        if required:
            raise AgentValidationError("证券代码不能为空，格式如 SH:600000")
        return None
    if not isinstance(value, str):
        raise AgentValidationError("证券代码需为字符串")
    security_id = value.strip().upper()
    if not SECURITY_PATTERN.fullmatch(security_id):
        raise AgentValidationError(
            "证券代码格式应为 市场:六位代码，例如 SH:600000、SZ:000858、BJ:430047")
    return security_id


def validate_as_of(value: Any, *, today: date | None = None) -> str:
    if value in (None, ""):
        current = today or datetime.now(SHANGHAI).date()
        return current.isoformat()
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value.strip()):
        raise AgentValidationError("as_of 需为 YYYY-MM-DD")
    parsed = date.fromisoformat(value.strip())
    current = today or datetime.now(SHANGHAI).date()
    if parsed > current:
        raise AgentValidationError("as_of 不能晚于今天")
    return parsed.isoformat()


def validate_run_id(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"agent_[0-9a-f]{8,32}", value.strip()):
        raise AgentValidationError("运行 ID 不合法")
    return value.strip()


@dataclass(slots=True)
class ToolContext:
    """工具执行上下文；``as_of`` 是所有读取的时间上界。"""

    environment: str = "dev"
    as_of: str = ""
    database: Any = None


@dataclass(slots=True)
class ToolResult:
    tool: str
    status: str = "ok"
    data: Any = None
    as_of: str | None = None
    source: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    elapsed_ms: int = 0

    def __post_init__(self) -> None:
        if self.status not in TOOL_STATUSES:
            raise ValueError(f"unknown tool status: {self.status}")

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "status": self.status,
            "as_of": self.as_of,
            "source": self.source,
            "data": self.data,
            "warnings": list(self.warnings),
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
        }


def summarize_run_status(tool_results: list[dict[str, Any]], *, answer: str | None,
                         truncated: bool = False) -> str:
    """按工具与回答实际结果给出运行状态，不把降级伪装成正常。"""
    if not answer:
        return "failed"
    statuses = {item.get("status") for item in tool_results}
    if truncated or statuses & set(DEGRADED_TOOL_STATUSES):
        return "partial"
    return "completed"
