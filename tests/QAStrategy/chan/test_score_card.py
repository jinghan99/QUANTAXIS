"""单股质量分（V2.0）卡片构造测试（打桩，不跑结构计算）。"""
from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan import score_card


def bars(n=300):
    return [SimpleNamespace(dt=datetime(2025, 1, 1), close=10.0, high=10.2, low=9.8, vol=1e6)] * n


def signal(kind="B1", day=1, status="confirmed"):
    return SimpleNamespace(
        type=kind, direction=1, dt=datetime(2025, 1, day),
        dt_confirm=datetime(2025, 1, day + 1), price_trigger=10.0,
        price_invalidate=9.5, strength=0.6, status=status,
        evidence={"obs": {"trend_stage": {"stage": "startup"}}},
    )


def scored(model, score, grade, parts=None):
    return {
        "model": model, "side": "left" if model == "B1" else "right",
        "score": score, "grade": grade, "completeness": 0.9,
        "risk_reward": 2.0, "parts": parts or {"trend": {"score": 10, "max": 20, "status": "available"}},
        "hard_filter": {"passed": True, "reasons": []},
    }


class TestBuildScoreCard(unittest.TestCase):
    def test_empty_when_no_candidates(self):
        result = SimpleNamespace(signals=[], symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=False, ret=lambda d: None, ma={60: None},
                                  close=10.0, high120=None)
        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=None):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["status"], "empty")
        self.assertIsNone(card["primary"])
        self.assertEqual(card["alternatives"], [])

    def test_picks_highest_score_and_lists_alternatives(self):
        signals = [signal("B1", 1), signal("B2", 5)]
        result = SimpleNamespace(signals=signals, symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=True, ret=lambda d: 0.05, ma={60: 9.0},
                                  close=10.0, high120=12.0)
        scores = {"B1": scored("B1", 63, "C"), "B2": scored("B2", 81, "A")}

        def fake_score(_result, sig, _metrics):
            return scores[sig.type]

        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=None), \
                mock.patch.object(score_card, "score_candidate_v2", side_effect=fake_score):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["status"], "available")
        self.assertEqual(card["primary"]["model"], "B2")
        self.assertEqual(card["primary"]["score"], 81)
        self.assertEqual([a["signal_type"] for a in card["alternatives"]], ["B1"])
        self.assertEqual(card["meta"]["minute_data"], "available")

    def test_invalidated_signal_never_becomes_primary(self):
        signals = [signal("B1", 1), signal("B2", 5, status="invalidated")]
        result = SimpleNamespace(signals=signals, symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=True, ret=lambda d: 0.05, ma={60: 9.0},
                                  close=10.0, high120=12.0)
        scores = {"B1": scored("B1", 61, "C"), "B2": scored("B2", 90, "S+")}

        def fake_score(_result, sig, _metrics):
            return scores[sig.type]

        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=None), \
                mock.patch.object(score_card, "score_candidate_v2", side_effect=fake_score):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["primary"]["signal_type"], "B1")
        self.assertEqual(card["primary"]["signal_status"], "confirmed")
        alt = {item["signal_type"]: item for item in card["alternatives"]}
        self.assertEqual(alt["B2"]["signal_status"], "invalidated")

    def test_expired_signal_never_becomes_primary(self):
        signals = [signal("B1", 1, status="expired"), signal("B2", 5)]
        result = SimpleNamespace(signals=signals, symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=True, ret=lambda d: 0.05, ma={60: 9.0},
                                  close=10.0, high120=12.0)
        scores = {"B1": scored("B1", 90, "S+"), "B2": scored("B2", 61, "C")}

        def fake_score(_result, sig, _metrics):
            return scores[sig.type]

        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=None), \
                mock.patch.object(score_card, "score_candidate_v2", side_effect=fake_score):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["primary"]["signal_type"], "B2")
        self.assertEqual(card["primary"]["signal_status"], "confirmed")
        alt = {item["signal_type"]: item for item in card["alternatives"]}
        self.assertEqual(alt["B1"]["signal_status"], "expired")

    def test_all_stale_candidates_return_stale_status(self):
        signals = [signal("B1", 1, status="invalidated"), signal("B2", 5, status="expired")]
        result = SimpleNamespace(signals=signals, symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=True, ret=lambda d: 0.05, ma={60: 9.0},
                                  close=10.0, high120=12.0)
        scores = {"B1": scored("B1", 70, "B"), "B2": scored("B2", 65, "B")}

        def fake_score(_result, sig, _metrics):
            return scores[sig.type]

        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=None), \
                mock.patch.object(score_card, "score_candidate_v2", side_effect=fake_score):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["status"], "stale")
        self.assertIsNone(card["primary"])
        self.assertEqual({item["signal_status"] for item in card["alternatives"]},
                         {"invalidated", "expired"})

    def test_includes_trend_continuation_candidate(self):
        result = SimpleNamespace(signals=[], symbol="SH600000")
        metrics = SimpleNamespace(minute_ready=False, ret=lambda d: None, ma={60: None},
                                  close=10.0, high120=None)
        trend = {"dt": datetime(2025, 1, 9), "dt_confirm": datetime(2025, 1, 9),
                 "price_trigger": 10.0, "price_invalidate": 9.6, "strength": 0.5,
                 "evidence": {"obs": {"trend_stage": {"stage": "main_up"}}}}
        with mock.patch.object(score_card, "analyze", return_value=result), \
                mock.patch.object(score_card, "build_metrics", return_value=metrics), \
                mock.patch.object(score_card, "detect_trend_continuation", return_value=trend), \
                mock.patch.object(score_card, "score_candidate_v2",
                                  return_value=scored("T4", 88, "S")):
            card = score_card.build_score_card(bars(), basis="bi")
        self.assertEqual(card["primary"]["model"], "T4")
        self.assertEqual(card["primary"]["signal_type"], "T4")


if __name__ == "__main__":
    unittest.main()
