"""ChanVPA 运行上下文契约测试（纯计算，不连库）。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAData.vpa.contracts import Evidence, InputUnavailable
from QUANTAXIS.QAStrategy.chanvpa.contracts import (
    STATUSES,
    STATUS_LABELS,
    ChanVpaRunContext,
    make_context,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")
AS_OF = date(2024, 12, 31)
DECISION = datetime(2024, 12, 31, 16, 0, tzinfo=SHANGHAI)
SESSIONS = (date(2024, 12, 30), AS_OF)


def evidence(**overrides) -> Evidence:
    payload = {
        "source": "project_daily_calendar",
        "data_version": "calendar-v1",
        "observed_through": AS_OF,
        "available_at": datetime(2024, 12, 31, 15, 30, tzinfo=SHANGHAI),
    }
    payload.update(overrides)
    return Evidence(**payload)


def context(**overrides) -> ChanVpaRunContext:
    payload = {
        "run_id": "run-1",
        "environment": "dev",
        "strategy_id": "chanvpa",
        "code_version": "test",
        "as_of_date": AS_OF,
        "decision_time": DECISION,
        "trading_dates": SESSIONS,
        "calendar_evidence": evidence(),
    }
    payload.update(overrides)
    return ChanVpaRunContext(**payload)


class StatusTests(unittest.TestCase):
    def test_every_status_has_chinese_label(self):
        self.assertEqual(set(STATUSES), set(STATUS_LABELS))
        for value, label in STATUS_LABELS.items():
            self.assertTrue(label.strip(), value)


class ValidateTests(unittest.TestCase):
    def test_valid_context_passes(self):
        context().validate()

    def test_rejects_other_strategy(self):
        with self.assertRaises(InputUnavailable):
            context(strategy_id="vpa").validate()

    def test_rejects_non_dev_environment(self):
        with self.assertRaises(InputUnavailable):
            context(environment="prod").validate()

    def test_rejects_decision_before_close(self):
        with self.assertRaises(InputUnavailable):
            context(decision_time=datetime(2024, 12, 31, 14, 59, tzinfo=SHANGHAI)).validate()

    def test_rejects_naive_decision_time(self):
        with self.assertRaises(InputUnavailable):
            context(decision_time=datetime(2024, 12, 31, 16, 0)).validate()

    def test_rejects_unordered_sessions(self):
        with self.assertRaises(InputUnavailable):
            context(trading_dates=(AS_OF, date(2024, 12, 30))).validate()

    def test_rejects_sessions_not_ending_at_as_of(self):
        with self.assertRaises(InputUnavailable):
            context(trading_dates=(date(2024, 12, 29), date(2024, 12, 30))).validate()

    def test_rejects_calendar_evidence_wrong_coverage(self):
        with self.assertRaises(InputUnavailable):
            context(calendar_evidence=evidence(observed_through=date(2024, 12, 30))).validate()

    def test_rejects_calendar_evidence_from_the_future(self):
        with self.assertRaises(InputUnavailable):
            context(calendar_evidence=evidence(
                available_at=DECISION + timedelta(minutes=1))).validate()


class MakeContextTests(unittest.TestCase):
    def test_builds_from_loaded_input(self):
        loaded = SimpleNamespace(
            meta={"effective_end": AS_OF.isoformat()},
            calendar={
                "sessions": SESSIONS,
                "data_version": "calendar-v1",
                "available_at": datetime(2024, 12, 31, 15, 30, tzinfo=SHANGHAI),
            },
        )
        built = make_context(loaded, code_version="test", run_id="run-9", decision_time=DECISION)
        self.assertEqual(built.run_id, "run-9")
        self.assertEqual(built.strategy_id, "chanvpa")
        self.assertEqual(built.as_of_date, AS_OF)
        self.assertEqual(built.trading_dates, SESSIONS)
        built.validate()


if __name__ == "__main__":
    unittest.main()
