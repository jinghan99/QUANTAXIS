"""图表契约测试：K 线、缠论图层、VPA 标记（纯计算）。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAIndicator.chanvpa.scoring import VpaObservation
from QUANTAXIS.QAStrategy.chanvpa.chart import build_chart
from QUANTAXIS.QAStrategy.chanvpa.strategy import analysis_payload
from QUANTAXIS.QAStrategy.chanvpa.strategy import ChanVpaAnalysis


def zigzag(points, bars_per_leg: int = 12, width: float = 0.3):
    bars = []
    start = date(2024, 1, 1)
    index = 0
    previous = float(points[0])
    for target in points[1:]:
        target = float(target)
        for step in range(1, bars_per_leg + 1):
            price = previous + (target - previous) * step / bars_per_leg
            open_ = previous + (target - previous) * (step - 0.5) / bars_per_leg
            bars.append(RawBar(
                symbol="SH600000",
                dt=datetime.combine(start + timedelta(days=index), time.min),
                open=open_,
                high=max(open_, price) + width,
                low=min(open_, price) - width,
                close=price,
                vol=1000.0,
                amount=1000.0 * price,
                freq="D",
                idx=index,
            ))
            index += 1
        previous = target
    return bars


def make_analysis(observations=()):
    bars = zigzag([10, 13, 11, 14, 12, 15, 13, 16, 14, 17])
    result = ChanEngine(ChanParams()).analyze(bars, symbol="SH600000", freq="D")
    return ChanVpaAnalysis(
        status="completed",
        security_id="SH:600000",
        name="测试",
        as_of_date=bars[-1].dt.date(),
        signals=(),
        notes=(),
        meta={"chan_params_hash": "abc123"},
        chan_result=result,
        bars=tuple(bars),
        observations=tuple(observations),
    )


class ChartTests(unittest.TestCase):
    def test_bars_and_chan_layers(self):
        analysis = make_analysis()
        chart = build_chart(analysis)
        self.assertEqual(chart["status"], "available")
        self.assertEqual(len(chart["bars"]), len(analysis.bars))
        first = chart["bars"][0]
        self.assertEqual(set(first), {"date", "open", "high", "low", "close", "vol", "amount"})
        self.assertTrue(chart["chan"]["bi"])
        self.assertTrue(chart["chan"]["fx"])
        self.assertEqual(chart["chan"]["adjustment"], "qfq")
        self.assertIn("bi", chart["chan"])
        self.assertEqual(chart["meta"]["price_basis"], "qfq")
        self.assertEqual(chart["meta"]["volume_unit"], "shares")

    def test_signals_mapped_to_lightweight_text(self):
        chart = build_chart(make_analysis())
        for signal in chart["chan"]["signals"]:
            self.assertEqual(set(signal), {"dt", "direction", "text"})
            self.assertTrue(signal["text"])

    def test_vpa_markers_filtered_and_labelled(self):
        observed = date(2024, 2, 1)
        observations = [
            VpaObservation("upward_price_volume_confirmation", "bullish", 10, observed, "confirmed"),
            VpaObservation("unknown_kind", "bullish", 11, observed, "confirmed"),
            VpaObservation("downward_price_volume_confirmation", "bearish", 12, observed, "failed"),
        ]
        chart = build_chart(make_analysis(observations))
        events = chart["vpa"]["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["label"], "需求")
        self.assertEqual(events[0]["tone"], "up")
        self.assertEqual(events[0]["date"], observed.isoformat())
        self.assertFalse(chart["vpa"]["truncated"])

    def test_marker_limit(self):
        observations = [
            VpaObservation("upward_price_volume_confirmation", "bullish", index,
                           date(2024, 1, 1) + timedelta(days=index), "confirmed")
            for index in range(100)
        ]
        chart = build_chart(make_analysis(observations))
        self.assertEqual(len(chart["vpa"]["events"]), 40)
        self.assertTrue(chart["vpa"]["truncated"])

    def test_payload_includes_structure_summary(self):
        analysis = make_analysis()
        structure = analysis_payload(analysis)["structure"]
        self.assertIsNotNone(structure)
        self.assertGreaterEqual(structure["bi_count"], 1)
        self.assertIn("signal_counts", structure)
        self.assertIn("position", structure)

    def test_missing_structure_is_explicit(self):
        analysis = make_analysis()
        chart = build_chart(ChanVpaAnalysis(
            status="completed", security_id=analysis.security_id, name=None,
            as_of_date=analysis.as_of_date, signals=(), notes=(), meta={},
            chan_result=None, bars=analysis.bars,
        ))
        self.assertEqual(chart["status"], "unavailable")
        self.assertIsNone(chart["chan"])
        self.assertTrue(chart["reason"])


if __name__ == "__main__":
    unittest.main()
