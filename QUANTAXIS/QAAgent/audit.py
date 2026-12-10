"""审计序列化：消息、工具参数哈希与引用清单。"""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any


def text_of(message: Any) -> str:
    """兼容字符串与 LangChain 1.x 内容块两种 content。"""
    content = getattr(message, "content", message)
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "".join(part for part in parts if part)
    return str(content)


def args_hash(arguments: Any) -> str:
    payload = json.dumps(arguments or {}, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), default=str)
    return sha256(payload.encode("utf-8")).hexdigest()[:32]


def serialize_message(message: Any) -> dict[str, Any]:
    role = getattr(message, "type", "unknown")
    record: dict[str, Any] = {"role": role, "content": text_of(message)}
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        record["tool_calls"] = [{
            "id": call.get("id"),
            "name": call.get("name"),
            "args": call.get("args") or {},
        } for call in tool_calls]
    tool_call_id = getattr(message, "tool_call_id", None)
    if tool_call_id:
        record["tool_call_id"] = tool_call_id
    return record


def citations_from(tool_calls: list[dict[str, Any]], labels: dict[str, str]) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None]] = set()
    for item in tool_calls:
        key = (item.get("tool"), item.get("as_of"))
        if key in seen:
            continue
        seen.add(key)
        citations.append({
            "tool": item.get("tool"),
            "label": labels.get(item.get("tool"), item.get("tool")),
            "status": item.get("status"),
            "as_of": item.get("as_of"),
            "source": item.get("source"),
        })
    return citations
