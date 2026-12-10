"""工具白名单与统一执行入口。

LLM 只能调用注册表内的只读工具；参数由 pydantic 校验，执行有超时，
任何异常都转成 ``failed`` 信封，绝不把异常抛回模型或接口。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
import logging
import re
import time
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from ..contracts import ToolContext, ToolResult

LOGGER = logging.getLogger(__name__)
_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="qa-agent-tool")


@dataclass(slots=True)
class ToolSpec:
    name: str
    label: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel, ToolContext], ToolResult]
    read_only: bool = True
    timeout_s: float = 15.0

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": f"{self.label}：{self.description}",
                "parameters": self.args_model.model_json_schema(),
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not spec.read_only:
            raise ValueError("Agent 仅允许注册只读工具")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", spec.name):
            raise ValueError("工具名只能包含字母、数字、下划线和短横线（OpenAI 函数名约束）")
        if spec.name in self._specs:
            raise ValueError(f"重复注册工具：{spec.name}")
        self._specs[spec.name] = spec

    def names(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(self._specs.values())

    def schemas(self) -> list[dict[str, Any]]:
        return [spec.schema() for spec in self._specs.values()]

    def label(self, name: str) -> str:
        spec = self._specs.get(name)
        return spec.label if spec else name

    def execute(self, name: str, arguments: Any, context: ToolContext) -> ToolResult:
        started = time.monotonic()
        spec = self._specs.get(name)
        if spec is None:
            return ToolResult(tool=str(name), status="failed",
                              error="工具不在白名单内", as_of=context.as_of)
        payload = arguments if isinstance(arguments, dict) else {}
        try:
            args = spec.args_model.model_validate(payload)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            field = ".".join(str(part) for part in first.get("loc", ()))
            detail = first.get("msg", "参数不合法")
            return ToolResult(tool=name, status="failed", as_of=context.as_of,
                              error=f"参数不合法：{field} {detail}".strip())
        try:
            future = _EXECUTOR.submit(spec.handler, args, context)
            result = future.result(timeout=spec.timeout_s)
        except FutureTimeout:
            return ToolResult(tool=name, status="unavailable", as_of=context.as_of,
                              error=f"工具执行超时（>{spec.timeout_s:g}s）")
        except Exception as exc:  # noqa: BLE001 - 工具失败必须转成显式状态
            LOGGER.exception("Agent tool %s failed", name)
            return ToolResult(tool=name, status="failed", as_of=context.as_of,
                              error=f"{type(exc).__name__}: {exc}")
        if not isinstance(result, ToolResult):
            return ToolResult(tool=name, status="failed", as_of=context.as_of,
                              error="工具返回了非法结果类型")
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        return result
