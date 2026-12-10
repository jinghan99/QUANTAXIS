"""身份、日期与运行状态契约（纯计算）。"""

from __future__ import annotations

from datetime import date
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import (AgentValidationError, ToolResult,
                                         summarize_run_status, validate_as_of,
                                         validate_question, validate_security_id)


class ContractTests(unittest.TestCase):
    def test_security_identity(self):
        self.assertEqual(validate_security_id("sh:600000"), "SH:600000")
        for bad in ("600000", "SH600000", "XX:600000", "SH:12345"):
            with self.subTest(bad=bad), self.assertRaises(AgentValidationError):
                validate_security_id(bad)
        self.assertIsNone(validate_security_id(""))

    def test_as_of_rejects_future(self):
        self.assertEqual(validate_as_of("2026-11-25", today=date(2026, 12, 4)),
                         "2026-11-25")
        with self.assertRaises(AgentValidationError):
            validate_as_of("2026-12-05", today=date(2026, 12, 4))
        with self.assertRaises(AgentValidationError):
            validate_as_of("2026/11/25", today=date(2026, 12, 4))

    def test_question_bounds(self):
        self.assertEqual(validate_question("  问题  "), "问题")
        with self.assertRaises(AgentValidationError):
            validate_question("")
        with self.assertRaises(AgentValidationError):
            validate_question("x" * 2001)

    def test_tool_result_status_and_payload(self):
        result = ToolResult(tool="market.bars", status="partial", data={"count": 1},
                            as_of="2026-12-04", source="stock_day_qfq",
                            warnings=["历史不足"])
        payload = result.to_dict()
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["warnings"], ["历史不足"])
        with self.assertRaises(ValueError):
            ToolResult(tool="x", status="unknown")

    def test_summarize_run_status(self):
        self.assertEqual(summarize_run_status([], answer="ok"), "completed")
        self.assertEqual(summarize_run_status([{"status": "unavailable"}], answer="ok"),
                         "partial")
        self.assertEqual(summarize_run_status([], answer=None), "failed")
        self.assertEqual(summarize_run_status([], answer="ok", truncated=True), "partial")


if __name__ == "__main__":
    unittest.main()
