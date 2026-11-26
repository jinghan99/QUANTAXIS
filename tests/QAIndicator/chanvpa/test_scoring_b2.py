"""B2 评分与信号装配测试（纯计算）。"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time
from types import SimpleNamespace
import unittest

from . import _bootstrap  # noqa: F401
from ._fixtures import make_features
from QUANTAXIS.QAIndicator.chanvpa.context import TrendContext
from QUANTAXIS.QAIndicator.chanvpa.legs import LegProfile
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams
from QUANTAXIS.QAIndicator.chanvpa.scoring import (
    B2Inputs,
    build_b2_signal,
    score_b2,
)

PARAMS = ChanVpaParams.load()
CONFIRM_INDEX = 16


def make_series():
    closes = [10.0 + 0.1 * index for index in range(10)]
    closes += [10.85 - 0.02 * index for index in range(6)]
    closes.append(11.0)
    closes += [11.0] * 13
    relative_volume = [1.0] * len(closes)
    relative_volume[CONFIRM_INDEX] = 1.6
    closes_locations = [None] * len(closes)
    closes_locations[CONFIRM_INDEX] = 0.85
    features = make_features(
        closes,
        volumes=[1000.0] * 10 + [400.0] * 6 + [1600.0] + [1000.0] * 13,
        relative_volume=relative_volume,
        close_locations=closes_locations,
    )
    return features


def make_signal(**overrides):
    payload = {
        "uid": "b2-1",
        "type": "B2",
        "direction": 1,
        "dt": datetime.combine(date(2024, 1, 14), time.min),
        "dt_confirm": datetime.combine(date(2024, 1, 17), time.min),
        "price_trigger": 11.0,
        "price_invalidate": 10.8,
        "evidence": {"b1_uid": "b1-1"},
    }
    payload.update(overrides)
    return SimpleNamespace(**payload)


def make_legs():
    up = LegProfile(
        direction=1, start_date=date(2024, 1, 1), end_date=date(2024, 1, 10),
        bar_count=10, high=11.0, low=9.9, price_change=1.0, return_pct=0.1,
        volume_mean=1000.0, volume_median=1000.0, relative_volume_mean=1.2,
        relative_volume_median=1.2, body_median=0.2, body_shrink_ratio=1.0,
        spread_mean=0.25, close_location_mean=0.6, lower_wick_max=0.0,
        upper_wick_max=0.0,
    )
    pullback = LegProfile(
        direction=-1, start_date=date(2024, 1, 11), end_date=date(2024, 1, 16),
        bar_count=6, high=10.9, low=10.7, price_change=-0.15, return_pct=-0.014,
        volume_mean=400.0, volume_median=400.0, relative_volume_mean=0.5,
        relative_volume_median=0.5, body_median=0.1, body_shrink_ratio=0.5,
        spread_mean=0.2, close_location_mean=0.4, lower_wick_max=0.1,
        upper_wick_max=0.1,
    )
    prior = LegProfile(
        direction=-1, start_date=date(2023, 12, 20), end_date=date(2023, 12, 24),
        bar_count=5, high=10.0, low=9.7, price_change=-0.4, return_pct=-0.04,
        volume_mean=900.0, volume_median=900.0, relative_volume_mean=1.0,
        relative_volume_median=1.0, body_median=0.2, body_shrink_ratio=1.0,
        spread_mean=0.3, close_location_mean=0.4, lower_wick_max=0.1,
        upper_wick_max=0.1,
    )
    return up, pullback, prior


def make_trend(**overrides):
    payload = {
        "close": 11.0, "ma20": 10.8, "ma60": 10.5, "ma120": 10.0,
        "slope20": 0.05, "lookback_high": 12.0, "lookback_low": 9.0,
        "position_ratio": 0.6, "weekly_status": "available",
        "weekly_trend": "up", "weekly_weeks": 10,
    }
    payload.update(overrides)
    return TrendContext(**payload)


def make_inputs(**overrides):
    up, pullback, prior = make_legs()
    payload = {
        "signal": make_signal(),
        "parent": SimpleNamespace(uid="b1-1", price_invalidate=10.5),
        "as_of": date(2024, 1, 17),
        "features": make_series(),
        "confirm_index": CONFIRM_INDEX,
        "up_leg": up,
        "pullback_leg": pullback,
        "prior_pullback_leg": prior,
        "up_leg_count": 2,
        "observations": (),
        "trend": make_trend(),
        "advance_low": 10.0,
        "advance_high": 11.0,
    }
    payload.update(overrides)
    return B2Inputs(**payload)


class ScoreTests(unittest.TestCase):
    def test_strong_setup_scores_full_and_passes_gate(self):
        scored = score_b2(make_inputs(), PARAMS)
        self.assertEqual(scored["score"], 100.0)
        self.assertEqual(scored["grade"], "S")
        self.assertEqual(scored["completeness"], 1.0)
        self.assertTrue(scored["hard_gate"]["passed"], scored["hard_gate"]["reasons"])
        self.assertEqual(scored["status"], "completed")
        self.assertAlmostEqual(scored["risk_reward"], 5.0)

    def test_pullback_volume_failure_blocks_gate(self):
        up, pullback, prior = make_legs()
        heavy = replace(pullback, volume_mean=950.0)
        scored = score_b2(make_inputs(pullback_leg=heavy), PARAMS)
        self.assertEqual(scored["parts"]["pullback_volume_contraction"]["score"], 0.0)
        self.assertFalse(scored["hard_gate"]["passed"])
        self.assertTrue(any("回调量比" in reason for reason in scored["hard_gate"]["reasons"]))

    def test_missing_demand_blocks_gate(self):
        features = make_series()
        features.loc[CONFIRM_INDEX, "relative_volume"] = 1.0
        features.loc[CONFIRM_INDEX, "close_location"] = 0.4
        scored = score_b2(make_inputs(features=features), PARAMS)
        self.assertFalse(scored["evidence"]["demand_bar"])
        self.assertFalse(scored["hard_gate"]["passed"])
        self.assertTrue(any("需求增强" in reason for reason in scored["hard_gate"]["reasons"]))

    def test_low_rr_blocks_gate(self):
        scored = score_b2(make_inputs(trend=make_trend(lookback_high=11.02)), PARAMS)
        self.assertLess(scored["risk_reward"], PARAMS.minimum_rr)
        self.assertFalse(scored["hard_gate"]["passed"])
        self.assertTrue(any("风险收益比" in reason for reason in scored["hard_gate"]["reasons"]))

    def test_missing_pullback_is_partial_without_grade(self):
        scored = score_b2(make_inputs(pullback_leg=None), PARAMS)
        self.assertEqual(scored["status"], "partial")
        self.assertLess(scored["completeness"], PARAMS.minimum_completeness)
        self.assertIsNone(scored["grade"])
        self.assertFalse(scored["hard_gate"]["passed"])

    def test_missing_weekly_trend_is_partial_but_complete_enough(self):
        scored = score_b2(make_inputs(trend=make_trend(weekly_status="missing", weekly_trend=None)), PARAMS)
        self.assertEqual(scored["status"], "partial")
        self.assertGreaterEqual(scored["completeness"], PARAMS.minimum_completeness)
        self.assertEqual(scored["parts"]["higher_timeframe"]["status"], "missing")

    def test_retrace_uses_advance_range_not_last_small_bi(self):
        scored = score_b2(make_inputs(advance_low=9.0, advance_high=12.0), PARAMS)
        self.assertAlmostEqual(scored["evidence"]["retrace_ratio"], 0.4333, places=4)
        self.assertEqual(scored["parts"]["pullback_depth"]["score"], 8.0)
        self.assertAlmostEqual(scored["evidence"]["target_price"], 12.0)

    def test_retrace_falls_back_to_last_bi_without_advance(self):
        scored = score_b2(make_inputs(advance_low=None, advance_high=None), PARAMS)
        self.assertAlmostEqual(scored["evidence"]["retrace_ratio"], 0.2727, places=4)

    def test_invalid_confirm_index_raises(self):
        with self.assertRaises(ValueError):
            score_b2(make_inputs(confirm_index=999), PARAMS)


class SignalTests(unittest.TestCase):
    def test_signal_contract_fields(self):
        signal = build_b2_signal(
            make_inputs(), PARAMS,
            security_id="SH:600000", name="浦发银行",
            security_payload={"snapshot_id": "dev-qfq-canonical"},
        )
        for key in (
            "security_id", "name", "as_of_date", "buy_type", "structure_state",
            "prior_advance_pct", "pullback_pct", "pullback_volume_ratio",
            "vpa_state", "score_parts", "score_total", "grade",
            "entry_reference", "stop_price", "rr", "valid_if", "invalid_if",
            "executable", "status", "completeness", "data_gaps", "meta",
        ):
            self.assertIn(key, signal)
        self.assertEqual(signal["buy_type"], "B2")
        self.assertEqual(signal["score_total"], 100.0)
        self.assertTrue(signal["executable"])
        self.assertEqual(signal["score_parts"]["risk"]["score"], 10.0)
        self.assertEqual(signal["meta"]["snapshot_id"], "dev-qfq-canonical")
        self.assertTrue(signal["vpa_state"]["no_supply"])

    def test_partial_signal_is_not_executable(self):
        signal = build_b2_signal(
            make_inputs(trend=make_trend(weekly_status="missing", weekly_trend=None)),
            PARAMS,
            security_id="SH:600000", name=None,
            security_payload={},
        )
        self.assertEqual(signal["status"], "partial")
        self.assertFalse(signal["executable"])


if __name__ == "__main__":
    unittest.main()
