"""服务编排：配置、健康检查、对话落库与失败语义（假模型 + 假仓库）。"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from pydantic import BaseModel

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import (AgentUnavailable, AgentValidationError,
                                         ToolContext, ToolResult)
from QUANTAXIS.QAAgent.service import AgentService
from QUANTAXIS.QAAgent.tools.registry import ToolRegistry, ToolSpec

SETTINGS = {
    "environment": "dev",
    "active": "p",
    "config_version": 2,
    "providers": {
        "p": {"label": "测试提供方", "type": "openai_compatible",
              "base_url": "http://127.0.0.1:9/v1", "model": "fake-model",
              "temperature": 0, "max_steps": 4, "timeout_s": 30,
              "api_key": "sk-test-000000"},
    },
}


class FakeRepository:
    def __init__(self, settings=None):
        self._settings = settings
        self.db = SimpleNamespace()
        self.runs: dict[str, dict] = {}
        self.messages_written: list[dict] = []
        self.tool_calls_written: list[dict] = []
        self.saved: list[dict] = []

    def settings(self):
        return self._settings

    def save_settings(self, document, *, updated_by="user"):
        self.saved.append(document)
        self._settings = dict(document, config_version=3, updated_by=updated_by)
        return self._settings

    def start_run(self, document):
        self.runs[document["run_id"]] = dict(document)

    def append_messages(self, run_id, messages):
        self.messages_written.extend(messages)

    def record_tool_calls(self, run_id, calls):
        self.tool_calls_written.extend(calls)

    def finish_run(self, run_id, status, **fields):
        self.runs[run_id].update({"status": status, **fields})

    def list_runs(self, limit=50):
        return list(self.runs.values())[:limit]

    def get_run(self, run_id):
        return self.runs.get(run_id)

    def messages(self, run_id):
        return self.messages_written

    def tool_calls(self, run_id):
        return self.tool_calls_written


class EchoArgs(BaseModel):
    security: str = "SH:600000"


def echo(args: EchoArgs, context: ToolContext) -> ToolResult:
    return ToolResult(tool="fake_echo", status="ok", data={"count": 1},
                      as_of=context.as_of, source="test")


def missing(args: EchoArgs, context: ToolContext) -> ToolResult:
    return ToolResult(tool="fake_missing", status="unavailable",
                      as_of=context.as_of, error="未采集")


class ScriptedModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages, **kwargs):
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index]


def registry_with(*specs) -> ToolRegistry:
    registry = ToolRegistry()
    for spec in specs:
        registry.register(spec)
    return registry


def tool_call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


class ServiceTests(unittest.TestCase):
    def build(self, model, repository=None):
        repository = repository or FakeRepository(SETTINGS)
        registry = registry_with(
            ToolSpec("fake_echo", "回显", "测试", EchoArgs, echo),
            ToolSpec("fake_missing", "缺失", "测试", EchoArgs, missing))
        service = AgentService(repository, environment="dev", registry=registry)
        return service, repository

    def test_health_reports_unavailable_without_settings(self):
        service, _ = self.build(ScriptedModel([]), FakeRepository(None))
        health = service.health()
        self.assertEqual(health["status"], "unavailable")
        self.assertIn("配置", health["error"])

    def test_health_reports_active_provider(self):
        service, _ = self.build(ScriptedModel([]))
        health = service.health()
        self.assertEqual(health["status"], "available")
        self.assertEqual(health["provider_id"], "p")
        self.assertEqual(health["model"], "fake-model")

    def test_chat_persists_run_messages_and_tools(self):
        model = ScriptedModel([
            tool_call("fake_echo", {"security": "SH:600000"}),
            AIMessage(content="结论：数据可用 [fake_echo @ 2026-12-04]"),
        ])
        service, repository = self.build(model)
        with patch("QUANTAXIS.QAAgent.service.build_chat_model", return_value=model):
            result = asyncio.run(service.chat("SH:600000 最近走势？",
                                              as_of="2026-12-04"))
        self.assertEqual(result["status"], "completed")
        self.assertIn("结论", result["answer"])
        self.assertEqual(len(result["citations"]), 1)
        self.assertEqual(result["citations"][0]["tool"], "fake_echo")
        self.assertEqual(len(repository.runs), 1)
        run = next(iter(repository.runs.values()))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["model"]["model"], "fake-model")
        self.assertNotIn("api_key", str(run))
        self.assertEqual([m["role"] for m in repository.messages_written],
                         ["human", "ai", "tool", "ai"])
        self.assertEqual(len(repository.tool_calls_written), 1)

    def test_chat_marks_partial_when_tool_unavailable(self):
        model = ScriptedModel([
            tool_call("fake_missing", {}),
            AIMessage(content="数据不可用 [fake_missing @ 2026-12-04]"),
        ])
        service, repository = self.build(model)
        with patch("QUANTAXIS.QAAgent.service.build_chat_model", return_value=model):
            result = asyncio.run(service.chat("查一下", as_of="2026-12-04"))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["warnings"])

    def test_chat_rejects_future_as_of(self):
        service, _ = self.build(ScriptedModel([AIMessage(content="x")]))
        future = (date.today() + timedelta(days=1)).isoformat()
        with self.assertRaises(AgentValidationError):
            asyncio.run(service.chat("问题", as_of=future))

    def test_chat_requires_configured_provider(self):
        service, _ = self.build(ScriptedModel([]), FakeRepository(None))
        with self.assertRaises(AgentUnavailable):
            asyncio.run(service.chat("问题"))

    def test_save_settings_sanitizes_and_keeps_key(self):
        service, repository = self.build(ScriptedModel([]))
        saved = service.save_settings({"providers": {"p": {
            "model": "new-model", "api_key": ""}}})
        self.assertEqual(saved["providers"]["p"]["model"], "new-model")
        self.assertTrue(saved["providers"]["p"]["has_key"])
        self.assertNotIn("api_key", saved["providers"]["p"])
        self.assertEqual(repository.saved[0]["providers"]["p"]["api_key"], "sk-test-000000")

    def test_missing_agent_dependencies_keep_service_mountable(self):
        repository = FakeRepository(SETTINGS)
        with patch("QUANTAXIS.QAAgent.tools.build_default_registry",
                   side_effect=ImportError("pydantic missing")):
            service = AgentService(repository, environment="dev", registry=None)
        self.assertIsNone(service.registry)
        self.assertEqual(service.health()["engine"], "ready")
        with self.assertRaises(AgentUnavailable):
            asyncio.run(service.chat("问题"))

    def test_run_detail_validates_id(self):
        service, _ = self.build(ScriptedModel([]))
        with self.assertRaises(AgentValidationError):
            service.run_detail("not-a-run")


if __name__ == "__main__":
    unittest.main()
