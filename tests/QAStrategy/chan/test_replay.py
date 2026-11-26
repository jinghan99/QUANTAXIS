"""R1：逐根回放（PIT）测试。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.insight import build_insight
from QUANTAXIS.QAStrategy.chan.replay import build_replay

POINTS = [
    10.0, 9.26, 10.46, 9.83, 9.56, 10.67, 9.92, 10.67,
    10.29, 10.9, 9.95, 9.85, 10.74, 10.48, 9.75, 11.03,
    10.93, 11.88, 12.53, 13.62, 13.11, 14.31, 13.8, 15.12,
    16.13, 16.7, 15.62, 15.82, 14.82, 15.55,
    16.8, 15.9, 17.2, 16.3, 17.8,
]


def build_bars(points=POINTS, per: int = 6, width: float = 0.12, symbol="SH600000"):
    bars = []
    dt = datetime(2024, 1, 2, 9, 30)
    idx = 0
    prev = points[0]
    for target in points[1:]:
        for k in range(1, per + 1):
            price = prev + (target - prev) * k / per
            open_ = prev + (target - prev) * (k - 0.5) / per
            bars.append(
                RawBar(
                    symbol=symbol, dt=dt, open=open_,
                    high=max(open_, price) + width, low=min(open_, price) - width,
                    close=price, vol=1000.0, amount=1000.0 * price,
                    freq="D", idx=idx,
                )
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target
    return bars


QUERY = {"start": "2024-01-02", "end": "2025-12-31", "basis": "bi"}


class TestInsightAsOf(unittest.TestCase):
    def setUp(self):
        self.bars = build_bars()

    def test_as_of_truncates_history(self):
        full = build_insight(self.bars, QUERY, "SH600000")
        cut = build_insight(self.bars, QUERY, "SH600000", as_of=150)
        self.assertEqual(cut["meta"]["history_bars"], 151)
        self.assertEqual(cut["meta"]["as_of"], self.bars[150].dt.date().isoformat())
        self.assertLessEqual(cut["meta"]["history_bars"], full["meta"]["history_bars"])

    def test_no_future_confirmed_events(self):
        cut = build_insight(self.bars, QUERY, "SH600000", as_of=150)
        as_of = cut["meta"]["as_of"]
        for event in cut["events"]["items"]:
            confirmed = event.get("confirmed_on")
            if confirmed:
                self.assertLessEqual(confirmed, as_of, msg=event["event_id"])

    def test_as_of_out_of_bounds(self):
        from QUANTAXIS.QAStrategy.chan.insight import InsightUnavailable

        with self.assertRaises(InsightUnavailable):
            build_insight(self.bars, QUERY, "SH600000", as_of=5)
        with self.assertRaises(InsightUnavailable):
            build_insight(self.bars, QUERY, "SH600000", as_of=len(self.bars))


class TestReplay(unittest.TestCase):
    def setUp(self):
        self.bars = build_bars()

    def test_steps_are_monotonic_and_compact(self):
        rep = build_replay(self.bars, QUERY, "SH600000", window=3)
        self.assertEqual(rep["status"], "available")
        self.assertEqual(len(rep["steps"]), 3)
        dates = [s["as_of"] for s in rep["steps"]]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(rep["meta"]["start"], dates[0])
        self.assertEqual(rep["meta"]["end"], dates[-1])
        for step in rep["steps"]:
            self.assertIn("probability", step)
            self.assertIn("events", step)

    def test_step_events_never_exceed_as_of(self):
        rep = build_replay(self.bars, QUERY, "SH600000", window=4)
        confirmed = {e["event_id"]: e.get("confirmed_on") for e in rep["events"]}
        for step in rep["steps"]:
            for event_id in step["events"]:
                self.assertLessEqual(confirmed[event_id] or "", step["as_of"])

    def test_window_bounds(self):
        with self.assertRaises(ValueError):
            build_replay(self.bars, QUERY, "SH600000", window=0)
        with self.assertRaises(ValueError):
            build_replay(self.bars, QUERY, "SH600000", window=9999)

    def test_structure_counts_are_monotonic(self):
        rep = build_replay(self.bars, QUERY, "SH600000", window=8)
        counts = [step["structure"] for step in rep["steps"]]
        for key in ("fx", "bi", "xd", "zs"):
            series = [c[key] for c in counts]
            self.assertEqual(series, sorted(series), msg=key)
        last = counts[-1]
        self.assertGreaterEqual(last["bi"], 1)

    def test_structure_prefix_never_exceeds_as_of(self):
        from QUANTAXIS.QAIndicator.chan.engine import analyze
        from QUANTAXIS.QAIndicator.chan.params import ChanParams
        from QUANTAXIS.QAStrategy.chan.insight import structure_counts

        result = analyze(list(self.bars), ChanParams(zs_basis="bi"))
        for index in (130, 160, len(self.bars) - 1):
            as_of = self.bars[index].dt.date().isoformat()
            counts = structure_counts(result, as_of)
            if counts["bi"]:
                self.assertLessEqual(
                    result.bis[counts["bi"] - 1].edt.date().isoformat(), as_of
                )
            if counts["bi"] < len(result.bis):
                self.assertGreater(
                    result.bis[counts["bi"]].edt.date().isoformat(), as_of
                )
            if counts["zs"]:
                self.assertLessEqual(
                    result.zs_list[counts["zs"] - 1].edt.date().isoformat(), as_of
                )


if __name__ == "__main__":
    unittest.main()
