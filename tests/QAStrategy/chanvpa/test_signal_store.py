"""已确认信号簿测试（临时目录）。"""
from __future__ import annotations

from datetime import date
import tempfile
import unittest
from pathlib import Path

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chanvpa.signal_store import SignalStore


def entry(uid: str, day: str) -> dict:
    return {"uid": uid, "type": "B2", "direction": 1, "dt": f"{day}T00:00:00",
            "dt_confirm": f"{day}T00:00:00", "price_trigger": 10.0,
            "price_invalidate": 9.5, "strength": 0.5, "grade": "normal",
            "evidence": {}}


class SignalStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SignalStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_and_dedupe(self):
        self.store.record("SH:600000", [entry("u1", "2026-11-16")])
        self.store.record("SH:600000", [entry("u1", "2026-11-16"), entry("u2", "2026-11-20")])
        loaded = self.store.load("SH:600000")
        self.assertEqual([item["uid"] for item in loaded], ["u1", "u2"])

    def test_within_window(self):
        entries = [entry("u1", "2026-11-16"), entry("u2", "2026-11-20")]
        selected = SignalStore.within_window(entries, date(2026, 11, 17), date(2026, 11, 24))
        self.assertEqual([item["uid"] for item in selected], ["u2"])

    def test_corrupt_file(self):
        (Path(self.tmp.name) / "SH_600000.json").write_text("{bad", encoding="utf-8")
        self.assertEqual(self.store.load("SH:600000"), [])


if __name__ == "__main__":
    unittest.main()
