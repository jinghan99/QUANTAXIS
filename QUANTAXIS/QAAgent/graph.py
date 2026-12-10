"""LangGraph 编排：agent ⇄ tools 循环 + 预算收尾。

LLM 只负责选择工具与组织语言；数字与状态全部来自工具信封。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from .audit import text_of
from .contracts import ToolContext
from .recorder import RunRecorder
from .tools.registry import ToolRegistry

LOGGER = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是 QUANTAXIS 的只读研究助手，服务于 A 股量化研究。

规则：
1. 只能依据工具返回的数据回答，不得编造价格、涨跌幅、日期、证券名称、指标或新闻。
2. 每个数字都要能追溯到某次工具调用，并在依据处标注 [工具名 @ as_of]。
3. 工具返回 unavailable / empty / partial 时，必须明确说明“数据不可用 / 未采集 / 不完整”，不得用估计值填补。
4. 证券一律使用“市场:代码”，例如 SH:600000，不要输出裸六位代码。
5. 不给出买入或卖出建议，不预测收益；只描述事实、规则与风险，结论标注为“研究观察”。
6. 回答使用简体中文，结构为：结论 → 依据 → 数据缺口 → 引用。保持简洁。
7. 问题超出数据范围（实时盘中、新闻、公告、传闻）时，直接说明无法回答及原因。
8. 不要调用未提供的工具，也不要请求写库、下单或修改配置。"""


class AgentState(TypedDict, total=False):
    messages: list[Any]
    steps: int
    tool_count: int
    tool_results: list[dict[str, Any]]
    recorder: Any
    as_of: str
    security: str | None
    answer: str | None
    truncated: bool


@dataclass(slots=True)
class GraphLimits:
    max_steps: int = 6
    max_tool_calls: int = 12

    @classmethod
    def from_provider(cls, provider: dict[str, Any]) -> "GraphLimits":
        steps = int(provider.get("max_steps") or 6)
        return cls(max_steps=max(1, min(steps, 12)), max_tool_calls=max(3, min(steps * 3, 24)))


def build_graph(model: Any, registry: ToolRegistry, context: ToolContext,
                recorder: RunRecorder, limits: GraphLimits):
    tool_schemas = registry.schemas()

    async def agent_node(state: AgentState) -> dict[str, Any]:
        messages: list[Any] = [SystemMessage(content=SYSTEM_PROMPT)]
        messages.append(SystemMessage(
            content=f"本次请求的 as_of={state.get('as_of')}；只能使用该日期及之前的数据。"))
        if state.get("security"):
            messages.append(SystemMessage(
                content=f"用户关注的证券是 {state['security']}，请优先查询该证券。"))
        messages.extend(state.get("messages") or [])
        response = await model.bind_tools(tool_schemas).ainvoke(messages)
        recorder.message(response)
        return {
            "messages": [*(state.get("messages") or []), response],
            "steps": int(state.get("steps") or 0) + 1,
        }

    async def tools_node(state: AgentState) -> dict[str, Any]:
        messages = list(state.get("messages") or [])
        last = messages[-1] if messages else None
        calls = list(getattr(last, "tool_calls", None) or [])
        used = int(state.get("tool_count") or 0)
        remaining = max(0, limits.max_tool_calls - used)
        results = list(state.get("tool_results") or [])
        executed = 0
        for index, call in enumerate(calls[:remaining]):
            name = str(call.get("name") or "")
            arguments = call.get("args") or {}
            call_id = call.get("id") or f"call_{used + index + 1}"
            recorder.emit({"type": "tool_started", "tool": name,
                           "label": registry.label(name)})
            result = await asyncio.to_thread(registry.execute, name, arguments, context)
            recorder.tool(name, arguments, result)
            results.append(result.to_dict())
            messages.append(ToolMessage(
                content=json.dumps(result.to_dict(), ensure_ascii=False, default=str),
                tool_call_id=call_id,
                name=name if name in registry.names() else None))
            recorder.emit({"type": "tool_finished", "tool": name,
                           "label": registry.label(name), "status": result.status,
                           "elapsed_ms": result.elapsed_ms, "error": result.error})
            executed += 1
        return {
            "messages": messages,
            "tool_results": results,
            "tool_count": used + executed,
            "truncated": bool(state.get("truncated")) or len(calls) > executed,
        }

    async def finalize_node(state: AgentState) -> dict[str, Any]:
        messages = list(state.get("messages") or [])
        last = messages[-1] if messages else None
        content = text_of(last).strip() if last is not None else ""
        pending_calls = bool(getattr(last, "tool_calls", None)) if last is not None else False
        if pending_calls or not content:
            text = ("分析未完成：工具调用或步骤预算已用尽。"
                    "已获取的数据见下方工具记录，请缩小问题范围后重试。")
            message = AIMessage(content=text)
            recorder.message(message)
            messages.append(message)
            return {"messages": messages, "answer": text, "truncated": True}
        return {"answer": content}

    def route(state: AgentState) -> str:
        messages = state.get("messages") or []
        last = messages[-1] if messages else None
        calls = getattr(last, "tool_calls", None) or []
        if (calls and int(state.get("steps") or 0) < limits.max_steps
                and int(state.get("tool_count") or 0) < limits.max_tool_calls):
            return "tools"
        return "finalize"

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("finalize", finalize_node)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route,
                                {"tools": "tools", "finalize": "finalize"})
    graph.add_edge("tools", "agent")
    graph.add_edge("finalize", END)
    return graph.compile()


def initial_state(question: str, as_of: str, recorder: RunRecorder,
                  security: str | None = None) -> AgentState:
    human = HumanMessage(content=question)
    recorder.message(human)
    return {
        "messages": [human],
        "steps": 0,
        "tool_count": 0,
        "tool_results": [],
        "recorder": recorder,
        "as_of": as_of,
        "security": security,
        "truncated": False,
    }
