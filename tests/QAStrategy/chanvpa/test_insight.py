"""洞察四区块测试（纯计算；回测复用缠论撮合）。"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import unittest

import pandas as pd

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.signals import Signal
from QUANTAXIS.QAStrategy.chanvpa.insight import (
    build_alerts,
    build_backtest,
    build_events,
    build_insight,
    build_probabilities,
    build_recommendation,
    build_vpa_events,
)
from QUANTAXIS.QAStrategy.chanvpa.strategy import ChanVpaAnalysis

AS_OF = date(2024, 3, 20)


def make_days(count: int = 20, end: date = AS_OF):
    return [end - timedelta(days=count - 1 - index) for index in range(count)]


def make_features(days):
    return pd.DataFrame({"date": days})


def signal_dict(
    uid: str = "b2-1",
    *,
    confirmed: date = AS_OF,
    observed: date = date(2024, 3, 19),
    score: float = 88.0,
    grade: str = "A",
    executable: bool = True,
    stop: float = 9.5,
    entry: float = 10.0,
    reasons=(),
):
    return {
        "security_id": "SH:600000",
        "structure_state": {
            "signal_uid": uid,
            "observed_on": observed.isoformat(),
            "confirmed_on": confirmed.isoformat(),
        },
        "stop_price": stop,
        "entry_reference": entry,
        "score_total": score,
        "grade": grade,
        "executable": executable,
        "hard_gate": {"passed": executable, "reasons": list(reasons)},
    }


def chan_signal(uid: str, day: date, *, confirmed: bool = True) -> Signal:
    return Signal(
        uid=uid, type="B2", direction=1, freq="D",
        dt=datetime.combine(day, time.min),
        price_trigger=10.0, price_invalidate=9.5, strength=0.5, grade="normal",
        evidence={},
        dt_confirm=datetime.combine(day, time.min) if confirmed else None,
    )


def make_analysis(signals, *, chan_signals=(), bars=(), features=None, last_close=10.5,
                  as_of=AS_OF):
    return ChanVpaAnalysis(
        status="completed",
        security_id="SH:600000",
        name="测试证券",
        as_of_date=as_of,
        signals=tuple(signals),
        notes=(),
        meta={"last_close": last_close, "bars": len(bars)},
        chan_result=SimpleNamespace(signals=list(chan_signals)),
        bars=tuple(bars),
        features=features if features is not None else make_features(make_days()),
    )


def make_bars(count: int = 150) -> list[RawBar]:
    bars = []
    start = date(2024, 1, 1)
    price = 10.0
    for index in range(count):
        previous = price
        price = 10.0 + 0.01 * index
        bars.append(RawBar(
            symbol="SH600000",
            dt=datetime.combine(start + timedelta(days=index), time.min),
            open=previous, high=max(previous, price) + 0.05,
            low=min(previous, price) - 0.05, close=price,
            vol=1000.0, amount=1000.0 * price, freq="D", idx=index,
        ))
    return bars


class EventTests(unittest.TestCase):
    def test_events_mark_invalidation_and_reason(self):
        analysis = make_analysis([
            signal_dict("b2-1", confirmed=date(2024, 3, 18), stop=9.5),
            signal_dict("b2-2", confirmed=date(2024, 3, 19), stop=10.8,
                        executable=False, reasons=("确认日未出现需求增强",)),
        ], last_close=10.5)
        events = build_events(analysis)
        by_uid = {item["event_id"].split(":")[-1]: item for item in events["items"]}
        self.assertEqual(by_uid["b2-1"]["status"], "confirmed")
        self.assertEqual(by_uid["b2-1"]["status_label"], "已确认")
        self.assertEqual(by_uid["b2-2"]["status"], "invalidated")
        self.assertIn("需求增强", by_uid["b2-2"]["reason"])
        self.assertEqual(events["counts"]["total"], 2)


class AlertTests(unittest.TestCase):
    def test_today_confirmed_and_pending_and_invalidated(self):
        days = make_days()
        analysis = make_analysis(
            [
                signal_dict("b2-today", confirmed=AS_OF, executable=True),
                signal_dict("b2-reject", confirmed=AS_OF, executable=False,
                            reasons=("确认日未出现需求增强",)),
                signal_dict("b2-old", confirmed=date(2024, 3, 12), stop=10.8),
            ],
            chan_signals=[chan_signal("b2-pending", AS_OF - timedelta(days=1), confirmed=False)],
            features=make_features(days),
            last_close=10.5,
        )
        events = build_events(analysis)
        alerts = build_alerts(analysis, events, latest_complete_date=AS_OF)
        kinds = [item["kind"] for item in alerts["items"]]
        self.assertIn("b2_confirmed", kinds)
        self.assertIn("b2_not_executable", kinds)
        self.assertIn("b2_invalidated", kinds)
        self.assertIn("b2_pending", kinds)
        self.assertTrue(alerts["is_today"])
        self.assertEqual(alerts["items"][0]["severity"], "critical")

    def test_not_latest_day_is_flagged(self):
        analysis = make_analysis([signal_dict()])
        alerts = build_alerts(analysis, build_events(analysis),
                              latest_complete_date=AS_OF + timedelta(days=1))
        self.assertFalse(alerts["is_today"])
        self.assertTrue(any("最新完整交易日" in note for note in alerts["notes"]))

    def test_no_events_reports_empty_summary(self):
        analysis = make_analysis([])
        alerts = build_alerts(analysis, build_events(analysis), latest_complete_date=AS_OF)
        self.assertEqual(alerts["items"], [])
        self.assertIn("无今日事件提醒", alerts["summary"])


class BacktestTests(unittest.TestCase):
    def test_unavailable_without_any_confirmed_b2(self):
        analysis = make_analysis([signal_dict(executable=False, reasons=("风险收益比不足",))],
                                 bars=make_bars())
        result = build_backtest(analysis)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("没有已确认 B2", result["reason"])
        self.assertIsNone(result["metrics"])
        self.assertEqual(result["benchmark"]["status"], "available")
        self.assertIsNotNone(result["benchmark"]["total_return"])

    def test_falls_back_to_structure_only_when_not_executable(self):
        bars = make_bars()
        signal = chan_signal("b2-structure", bars[100].dt.date())
        analysis = make_analysis(
            [signal_dict("b2-structure", executable=False, reasons=("RR 不足",))],
            chan_signals=[signal], bars=bars,
        )
        result = build_backtest(analysis)
        self.assertIn(result["status"], ("available", "degraded"), result.get("errors"))
        self.assertEqual(result["basis"], "structure_only")
        self.assertIn("未加执行门槛", result["note"])

    def test_runs_with_executable_signal(self):
        bars = make_bars()
        signal = chan_signal("b2-exec", bars[100].dt.date())
        analysis = make_analysis(
            [signal_dict("b2-exec")], chan_signals=[signal], bars=bars, last_close=11.4,
        )
        result = build_backtest(analysis)
        self.assertIn(result["status"], ("available", "degraded"), result.get("errors"))
        self.assertEqual(result["basis"], "executable")
        self.assertIn("config", result)


class ProbabilityTests(unittest.TestCase):
    def test_horizons_present_and_labelled_in_sample(self):
        bars = make_bars()
        signal = chan_signal("b2-1", bars[100].dt.date())
        analysis = make_analysis([signal_dict("b2-1")], chan_signals=[signal], bars=bars)
        payload = build_probabilities(analysis)
        self.assertEqual(payload["validation_status"], "in_sample_descriptive_not_oos")
        first = payload["horizons"]["1"]
        self.assertTrue(first["degraded"])
        self.assertIsNotNone(first["up_probability"])
        self.assertIsNotNone(first["base_sample_size"])
        self.assertEqual(sorted(payload["horizons"]), ["1", "10", "20", "3", "5"])
        self.assertEqual(payload["cohort"], "confirmed_b2")

    def test_missing_structure_is_unavailable(self):
        analysis = replace(make_analysis([]), chan_result=None)
        payload = build_probabilities(analysis)
        self.assertEqual(payload["status"], "unavailable")


class VpaEventTests(unittest.TestCase):
    def test_returns_recent_labelled_events(self):
        from QUANTAXIS.QAIndicator.chanvpa.scoring import VpaObservation
        observations = (
            VpaObservation("upward_price_volume_confirmation", "bullish", 5,
                           date(2024, 3, 1), "confirmed"),
            VpaObservation("unknown_kind", "neutral", 6, date(2024, 3, 2), "confirmed"),
            VpaObservation("downward_price_volume_confirmation", "bearish", 7,
                           date(2024, 3, 3), "failed"),
            VpaObservation("absorption_strength", "bullish", 8,
                           date(2024, 3, 4), "confirmed"),
        )
        analysis = make_analysis([], bars=make_bars())
        analysis = __import__("dataclasses").replace(analysis, observations=observations)
        payload = build_vpa_events(analysis, limit=1)
        self.assertEqual(payload["total"], 2)
        self.assertTrue(payload["truncated"])
        self.assertEqual(payload["items"][0]["label"], "承接")
        self.assertEqual(payload["items"][0]["tone"], "up")


class RecommendationTests(unittest.TestCase):
    def test_structure_only_signal_reports_probabilities(self):
        bars = make_bars()
        signal = chan_signal("b2-1", bars[100].dt.date())
        analysis = make_analysis(
            [signal_dict("b2-1", executable=False, reasons=("RR 不足",))],
            chan_signals=[signal], bars=bars,
        )
        probabilities = build_probabilities(analysis)
        payload = build_recommendation(analysis, probabilities)
        self.assertEqual(payload["state"], "structure_only")
        self.assertIsNotNone(payload["buy_probability"])
        self.assertIsNotNone(payload["sell_probability"])
        self.assertEqual(payload["basis"], "base_rate")
        self.assertTrue(payload["degraded"])

    def test_no_signal_state(self):
        analysis = make_analysis([], bars=make_bars())
        payload = build_recommendation(analysis, build_probabilities(analysis))
        self.assertEqual(payload["state"], "no_signal")
        self.assertIn("没有已确认 B2", payload["label"])


class AggregateTests(unittest.TestCase):
    def test_partial_when_backtest_unavailable(self):
        analysis = make_analysis([signal_dict(executable=False, reasons=("RR 不足",))],
                                 bars=make_bars())
        insight = build_insight(analysis, latest_complete_date=AS_OF)
        self.assertEqual(insight["status"], "partial")
        self.assertEqual(insight["backtest"]["status"], "unavailable")
        for key in ("alerts", "events", "backtest", "probabilities"):
            self.assertIn(key, insight)


if __name__ == "__main__":
    unittest.main()
