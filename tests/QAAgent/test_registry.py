"""工具白名单、参数校验与失败信封。"""

from __future__ import annotations

import re
import time
import unittest

from pydantic import BaseModel

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import ToolContext, ToolResult
from QUANTAXIS.QAAgent.tools.registry import ToolRegistry, ToolSpec


class EchoArgs(BaseModel):
    security: str


class CountArgs(BaseModel):
    days: int


def echo(args: EchoArgs, context: ToolContext) -> ToolResult:
    return ToolResult(tool="fake_echo", status="ok", data={"security": args.security},
                      as_of=context.as_of, source="test")


def boom(args: EchoArgs, context: ToolContext) -> ToolResult:
    raise RuntimeError("upstream exploded")


def slow(args: CountArgs, context: ToolContext) -> ToolResult:
    time.sleep(0.3)
    return ToolResult(tool="fake_slow", status="ok")


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.registry.register(ToolSpec("fake_echo", "回显", "测试工具",
                                        EchoArgs, echo, timeout_s=1))
        self.registry.register(ToolSpec("fake_boom", "异常", "抛错",
                                        EchoArgs, boom, timeout_s=1))
        self.registry.register(ToolSpec("fake_slow", "慢", "超时",
                                        CountArgs, slow, timeout_s=0.05))
        self.context = ToolContext(environment="dev", as_of="2026-12-04")

    def test_only_readonly_tools_registered(self):
        with self.assertRaises(ValueError):
            self.registry.register(ToolSpec("fake_write", "写", "不允许",
                                            EchoArgs, echo, read_only=False))

    def test_default_tool_names_match_openai_pattern(self):
        from QUANTAXIS.QAAgent.tools import build_default_registry

        names = build_default_registry().names()
        self.assertIn("funnel_advice", names)
        for name in names:
            self.assertRegex(name, r"^[A-Za-z0-9_-]+$")

    def test_schema_exposes_parameters(self):
        names = {schema["function"]["name"] for schema in self.registry.schemas()}
        self.assertEqual(names, {"fake_echo", "fake_boom", "fake_slow"})
        schema = self.registry.schemas()[0]
        self.assertIn("properties", schema["function"]["parameters"])

    def test_success(self):
        result = self.registry.execute("fake_echo", {"security": "SH:600000"},
                                       self.context)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data, {"security": "SH:600000"})
        self.assertGreaterEqual(result.elapsed_ms, 0)

    def test_unknown_tool_rejected(self):
        result = self.registry.execute("market.place_order", {}, self.context)
        self.assertEqual(result.status, "failed")
        self.assertIn("白名单", result.error)

    def test_invalid_arguments(self):
        result = self.registry.execute("fake_echo", {}, self.context)
        self.assertEqual(result.status, "failed")
        self.assertIn("参数不合法", result.error)

    def test_handler_exception_is_converted(self):
        result = self.registry.execute("fake_boom", {"security": "SH:600000"},
                                       self.context)
        self.assertEqual(result.status, "failed")
        self.assertIn("upstream exploded", result.error)

    def test_timeout_is_unavailable(self):
        result = self.registry.execute("fake_slow", {"days": 1}, self.context)
        self.assertEqual(result.status, "unavailable")
        self.assertIn("超时", result.error)


if __name__ == "__main__":
    unittest.main()
