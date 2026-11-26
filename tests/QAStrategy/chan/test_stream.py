"""Wave 2：流式信号簿测试（纯计算）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.stream import StreamSignals, collect_streaming_signals


class Sig:
    def __init__(self, sig_type, day):
        self.type = sig_type
        self.dt = datetime(2024, 1, 1) + timedelta(days=day)
        self.dt_confirm = self.dt


class Result:
    def __init__(self, signals):
        self.signals = list(signals)


class TestStreamSignals(unittest.TestCase):
    def test_dedupe_by_type_and_dt(self):
        book = StreamSignals()
        book.ingest([Sig("B1", 1), Sig("B1", 1), Sig("B2", 1)])
        self.assertEqual(len(book.signals), 2)

    def test_first_seen_is_kept(self):
        book = StreamSignals()
        first = Sig("B1", 1)
        book.ingest([first])
        book.ingest([Sig("B1", 1)])
        self.assertIs(book.signals[0], first)

    def test_superseded_marking(self):
        book = StreamSignals()
        book.ingest([Sig("B1", 1), Sig("B1", 2)])
        final_keys = {("B1", book.signals[1].dt)}
        book.ingest([], final_keys=final_keys)
        self.assertEqual(len(book.superseded), 1)
        self.assertEqual(len(book.signals), 2)

    def test_collect_streaming_signals_keeps_lost_signal(self):
        bars = list(range(300))

        def fake_analyze(window, params):
            # 第 250 根时出现一个信号；窗口超过 280 根后该信号消失
            signals = []
            if len(window) >= 250:
                signals.append(Sig("B1", 1))
            if len(window) >= 280:
                signals = []
            return Result(signals)

        book = collect_streaming_signals(bars, None, fake_analyze, min_history=250, step=1)
        self.assertEqual(len(book.signals), 1)
        self.assertEqual(len(book.superseded), 1)


if __name__ == "__main__":
    unittest.main()
