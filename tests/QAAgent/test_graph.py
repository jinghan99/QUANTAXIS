"""LangGraph 编排：工具循环、预算耗尽与降级状态（使用脚本化假模型）。"""

from __future__ import annotations

import asyncio
import unittest

from langchain_core.messages import AIMessage
from pydantic import BaseModel

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import ToolContext, ToolResult
from QUANTAXIS.QAAgent.graph import GraphLimits, build_graph, initial_state
from QUANTAXIS.QAAgent.recorder import RunRecorder
from QUANTAXIS.QAAgent.tools.registry import ToolRegistry, ToolSpec


class EchoArgs(BaseModel):
    security: str = "SH:600000"


class ScriptedModel:
    """只实现图需要的 bind_tools / ainvoke，避免依赖真实模型。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages, **kwargs):
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index]


def call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def echo(args: EchoArgs, context: ToolContext) -> ToolResult:
    return ToolResult(tool="fake_echo", status="ok",
                      data={"security": args.security, "count": 1},
                      as_of=context.as_of, source="test")


def missing(args: EchoArgs, context: ToolContext) -> ToolResult:
    return ToolResult(tool="fake_missing", status="unavailable",
                      as_of=context.as_of, error="未采集")


def run_graph(model, limits=None):
    registry = ToolRegistry()
    registry.register(ToolSpec("fake_echo", "回显", "测试", EchoArgs, echo))
    registry.register(ToolSpec("fake_missing", "缺失", "测试", EchoArgs, missing))
    recorder = RunRecorder()
    graph = build_graph(model, registry,
                        ToolContext(environment="dev", as_of="2026-12-04"),
                        recorder, limits or GraphLimits())
    state = initial_state("SH:600000 最近走势？", "2026-12-04", recorder)
    result = asyncio.run(graph.ainvoke(state, config={"recursion_limit": 10}))
    return result, recorder, registry


class GraphTests(unittest.TestCase):
    def test_tool_call_then_answer(self):
        model = ScriptedModel([
            call("fake_echo", {"security": "SH:600000"}, "call_1"),
            AIMessage(content="结论：数据正常 [market_bars @ 2026-12-04]"),
        ])
        result, recorder, registry = run_graph(model)
        self.assertEqual(model.calls, 2)
        self.assertIn("结论", result["answer"])
        self.assertEqual(len(result["tool_results"]), 1)
        self.assertEqual(result["tool_results"][0]["status"], "ok")
        roles = [message["role"] for message in recorder.messages]
        self.assertEqual(roles, ["human", "ai", "tool", "ai"])
        self.assertEqual(model.bound_tools[0]["function"]["name"], "fake_echo")

    def test_budget_exhaustion_truncates(self):
        responses = [call("fake_echo", {}, f"call_{index}") for index in range(10)]
        result, recorder, _ = run_graph(ScriptedModel(responses),
                                        GraphLimits(max_steps=4, max_tool_calls=2))
        self.assertTrue(result["truncated"])
        self.assertIn("预算", result["answer"])
        self.assertEqual(len(result["tool_results"]), 2)

    def test_missing_tool_data_is_recorded(self):
        model = ScriptedModel([
            call("fake_missing", {}, "call_1"),
            AIMessage(content="数据不可用：未采集 [fake_missing @ 2026-12-04]"),
        ])
        result, _, _ = run_graph(model)
        self.assertEqual(result["tool_results"][0]["status"], "unavailable")

    def test_unknown_tool_call_fails_closed(self):
        model = ScriptedModel([
            call("market.place_order", {}, "call_1"),
            AIMessage(content="无法执行该请求"),
        ])
        result, _, _ = run_graph(model)
        self.assertEqual(result["tool_results"][0]["status"], "failed")
        self.assertIn("白名单", result["tool_results"][0]["error"])


if __name__ == "__main__":
    unittest.main()
