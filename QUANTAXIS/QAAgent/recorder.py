"""运行记录器：按发生顺序收集消息与工具调用，供服务层一次性落库。"""

from __future__ import annotations

import json
from typing import Any

from .audit import args_hash, serialize_message
from .contracts import ToolResult


class RunRecorder:
    def __init__(self, sink: Any = None):
        self.sink = sink
        self.messages: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.warnings: list[str] = []

    def emit(self, event: dict[str, Any]) -> None:
        if self.sink is None:
            return
        try:
            self.sink.push(event)
        except Exception:  # noqa: BLE001 - 事件推送失败不影响分析
            pass

    def message(self, message: Any) -> None:
        self.messages.append(serialize_message(message))

    def tool(self, name: str, arguments: Any, result: ToolResult) -> None:
        self.tool_calls.append({
            "tool": name,
            "args_hash": args_hash(arguments),
            "args": arguments if isinstance(arguments, dict) else {},
            "status": result.status,
            "as_of": result.as_of,
            "source": result.source,
            "elapsed_ms": result.elapsed_ms,
            "rows": _rows(result.data),
            "error": result.error,
        })
        self.warnings.extend(result.warnings)
        if result.status != "ok" and result.error:
            self.warnings.append(f"{name}: {result.error}")
        self.messages.append({
            "role": "tool",
            "tool": name,
            "tool_call_id": None,
            "status": result.status,
            "content": json.dumps(result.to_dict(), ensure_ascii=False, default=str),
        })


def _rows(data: Any) -> int | None:
    if isinstance(data, dict):
        if isinstance(data.get("count"), int):
            return data["count"]
        items = data.get("items")
        if isinstance(items, list):
            return len(items)
    if isinstance(data, list):
        return len(data)
    return None
