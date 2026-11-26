"""阶段历史本地存储测试（临时目录，不碰真实缓存）。"""
from __future__ import annotations

from datetime import date
import tempfile
import unittest
from pathlib import Path

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chanvpa.phase_store import PhaseStore


class PhaseStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PhaseStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_previous_returns_strictly_earlier_entry(self):
        self.store.record("SH:600000", date(2026, 11, 20), {
            "phase": 2, "phase_label": "供应减弱", "composite": 55.0, "decision": "watch"})
        self.store.record("SH:600000", date(2026, 11, 23), {
            "phase": 3, "phase_label": "供应衰竭", "composite": 61.0, "decision": "supply_watch"})
        previous = self.store.previous("SH:600000", date(2026, 11, 23))
        self.assertEqual(previous["phase"], 2)
        self.assertEqual(previous["as_of"], "2026-11-20")

    def test_no_previous_on_first_day(self):
        self.store.record("SH:600000", date(2026, 11, 23), {"phase": 3})
        self.assertIsNone(self.store.previous("SH:600000", date(2026, 11, 23)))

    def test_same_day_is_updated_not_duplicated(self):
        self.store.record("SH:600000", date(2026, 11, 23), {"phase": 1})
        self.store.record("SH:600000", date(2026, 11, 23), {"phase": 4})
        previous = self.store.previous("SH:600000", date(2026, 11, 24))
        self.assertEqual(previous["phase"], 4)

    def test_corrupt_file_is_ignored(self):
        path = Path(self.tmp.name) / "SH_600000.json"
        path.write_text("{not-json", encoding="utf-8")
        self.assertIsNone(self.store.previous("SH:600000", date(2026, 11, 23)))
        self.store.record("SH:600000", date(2026, 11, 23), {"phase": 2})
        self.assertEqual(self.store.previous("SH:600000", date(2026, 11, 24))["phase"], 2)


if __name__ == "__main__":
    unittest.main()
