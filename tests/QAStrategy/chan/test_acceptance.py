"""验收判定规则测试。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.acceptance import (
    VERDICT_RESEARCH_ONLY,
    VERDICT_STRUCTURE_BROKEN,
    VERDICT_USABLE,
    verdict_of,
)


def gate(layer, verdict, gid="g"):
    return {"layer": layer, "id": gid, "verdict": verdict}


class TestVerdict(unittest.TestCase):
    def test_all_pass_is_usable(self):
        gates = [gate("structure", "pass"), gate("strategy", "pass")]
        self.assertEqual(verdict_of(gates), VERDICT_USABLE)

    def test_structure_failure_dominates(self):
        gates = [gate("structure", "fail"), gate("strategy", "pass")]
        self.assertEqual(verdict_of(gates), VERDICT_STRUCTURE_BROKEN)

    def test_strategy_blocked_is_research_only(self):
        gates = [gate("structure", "pass"), gate("strategy", "blocked")]
        self.assertEqual(verdict_of(gates), VERDICT_RESEARCH_ONLY)

    def test_missing_evidence_is_not_pass(self):
        gates = [gate("structure", "pass"), gate("strategy", "no_evidence")]
        self.assertEqual(verdict_of(gates), VERDICT_RESEARCH_ONLY)

    def test_empty_structure_is_not_usable(self):
        self.assertEqual(verdict_of([gate("strategy", "pass")]), VERDICT_STRUCTURE_BROKEN)

    def test_current_evidence_verdict(self):
        """当前证据下（60min 否决 + 三项阻塞）结论必须是研究态。"""
        gates = [gate("structure", "pass") for _ in range(3)] + [
            gate("strategy", "pass") for _ in range(4)
        ] + [
            gate("strategy", "fail"),
            gate("strategy", "blocked"),
            gate("strategy", "blocked"),
            gate("strategy", "blocked"),
        ]
        self.assertEqual(verdict_of(gates), VERDICT_RESEARCH_ONLY)
