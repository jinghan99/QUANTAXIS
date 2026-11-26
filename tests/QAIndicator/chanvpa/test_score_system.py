"""三评分体系：参数、门控、纯计算集成测试。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import unittest

import pandas as pd

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAIndicator.chanvpa.chan_score import score_chan
from QUANTAXIS.QAIndicator.chanvpa.score_system import (
    build_advice, build_score_system, evaluate_gates, score_bands,
)
from QUANTAXIS.QAIndicator.chanvpa.score_system_params import ScoreSystemParams
from QUANTAXIS.QAIndicator.vpa.features import calculate_features

PARAMS = ScoreSystemParams.load()
FEATURE_PARAMS = SimpleNamespace(
    normalization_window=20, atr_window=14,
    volume_profile_window=20, volume_profile_bins=10,
)


def zigzag(points, bars_per_leg: int = 20, width: float = 0.3):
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
                open=open_, high=max(open_, price) + width,
                low=min(open_, price) - width, close=price,
                vol=1000.0, amount=1000.0 * price, freq="D", idx=index,
            ))
            index += 1
        previous = target
    return bars


def features_from(bars):
    rows = [{
        "date": bar.dt.date(), "security_id": "SH:600000",
        "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
        "volume": bar.vol, "amount": bar.amount,
    } for bar in bars]
    frame = pd.DataFrame.from_records(rows)
    return calculate_features(frame, FEATURE_PARAMS)


class ParamsTests(unittest.TestCase):
    def test_defaults_and_hash(self):
        self.assertEqual(PARAMS.top_chan, 0.4)
        self.assertEqual(sum(PARAMS.snapshot[name] for name in
                             ("chan_structure", "chan_bi_zs", "chan_divergence",
                              "chan_buy_type", "chan_risk")), 100)
        self.assertEqual(PARAMS.params_hash(), PARAMS.hash)
        self.assertEqual(len(PARAMS.params_hash()), 16)

    def test_rejects_bad_weights(self):
        payload = PARAMS.snapshot
        payload["top_chan"] = 0.5
        with self.assertRaises(ValueError):
            ScoreSystemParams.from_mapping(payload)


class GateTests(unittest.TestCase):
    def gate(self, **overrides):
        base = dict(chan_score=80, supply_score=70, demand_score=70,
                    vpa_score=70, trend_score=70, buy_status="confirmed",
                    buy_type="B2", params=PARAMS)
        base.update(overrides)
        return evaluate_gates(**base)

    def test_supply_high_demand_low_is_supply_watch(self):
        result = self.gate(supply_score=80, demand_score=40, vpa_score=60)
        self.assertEqual(result["decision"], "supply_watch")
        self.assertEqual(result["phase"], 3)
        self.assertIn("需求未进入", "；".join(result["unmet"]))

    def test_demand_high_supply_low_is_demand_attempt(self):
        result = self.gate(supply_score=40, demand_score=80, vpa_score=60)
        self.assertEqual(result["decision"], "demand_attempt")
        self.assertEqual(result["phase"], 4)

    def test_candidate_requires_buy_and_supply(self):
        self.assertEqual(self.gate()["decision"], "trend_confirmed")
        self.assertEqual(self.gate(trend_score=50)["decision"], "demand_confirmed")
        self.assertEqual(self.gate(trend_score=50, demand_score=60)["decision"], "candidate")

    def test_supply_watch_beats_generic_watch(self):
        result = self.gate(chan_score=65, vpa_score=60, supply_score=80, demand_score=40)
        self.assertEqual(result["decision"], "supply_watch")

    def test_invalidated_is_risk_exit(self):
        self.assertEqual(self.gate(buy_status="invalidated")["decision"], "risk_exit")

    def test_missing_module_is_insufficient(self):
        result = self.gate(chan_score=None)
        self.assertEqual(result["decision"], "insufficient")
        self.assertIsNone(result["phase"])

    def test_bands(self):
        bands = score_bands(80, 40, 85, 66)
        self.assertEqual(bands["supply"], "供应衰竭")
        self.assertEqual(bands["demand"], "需求较弱")
        self.assertEqual(bands["vpa"], "供应衰竭但需求未接管")


class AdviceTests(unittest.TestCase):
    def test_gate_wins_over_composite(self):
        advice = build_advice(
            composite=61.6, gates={"decision": "supply_watch"},
            chan=80, supply=67.3, demand=44.7, trend=40,
        )
        self.assertEqual(advice["tone"], "caution")
        self.assertEqual(advice["label"], "供应衰竭观察")
        self.assertEqual(advice["composite_band"], "中性")
        self.assertIn("等待需求确认", advice["action"])

    def test_insufficient_has_no_composite(self):
        advice = build_advice(
            composite=None, gates={"decision": "insufficient"},
            chan=None, supply=50, demand=30, trend=40,
        )
        self.assertEqual(advice["tone"], "unknown")
        self.assertIsNone(advice["composite_band"])
        self.assertIn("不可评估", advice["summary"])

    def test_trend_confirmed_is_positive(self):
        advice = build_advice(
            composite=78, gates={"decision": "trend_confirmed"},
            chan=80, supply=70, demand=75, trend=70,
        )
        self.assertEqual(advice["tone"], "positive")
        self.assertEqual(advice["composite_band"], "较强")


class ModuleTests(unittest.TestCase):
    def test_b1_is_scored(self):
        bars = zigzag([10, 12, 11, 13])[:30]
        signal = SimpleNamespace(type="B1", direction=1,
                                 dt_confirm=bars[25].dt, strength=0.6,
                                 price_invalidate=10.5, price_trigger=11.0)
        chan_result = SimpleNamespace(bars_raw=bars, signals=[signal],
                                      trends=[], zs_list=[], bis=[])
        result = score_chan(chan_result, bars, bars[-1].dt.date(), PARAMS)
        self.assertEqual(result["buy_status"], "confirmed")
        self.assertNotEqual(result["status"], "insufficient")
        self.assertGreater(result["parts"]["buy_type"]["score"], 0)

    def test_b3_is_scored(self):
        bars = zigzag([10, 12, 11, 13])[:30]
        signal = SimpleNamespace(type="B3", direction=1,
                                 dt_confirm=bars[25].dt, strength=0.5,
                                 price_invalidate=10.5, price_trigger=11.0)
        zone = SimpleNamespace(zg=10.8, zd=10.2, seg_cnt=3, level=1)
        chan_result = SimpleNamespace(bars_raw=bars, signals=[signal],
                                      trends=[], zs_list=[zone], bis=[])
        result = score_chan(chan_result, bars, bars[-1].dt.date(), PARAMS)
        self.assertEqual(result["buy_status"], "confirmed")
        self.assertGreater(result["parts"]["buy_type"]["score"], 0)

    def test_system_returns_modules_and_gates(self):
        bars = zigzag([10, 13, 11, 14, 12, 15, 13, 16, 14, 17, 15, 18])
        chan_result = ChanEngine(ChanParams()).analyze(bars, symbol="SH600000", freq="D")
        features = features_from(bars)
        result = build_score_system(
            chan_result, features, bars, (), bars[-1].dt.date(), PARAMS)
        self.assertEqual(result["version"], PARAMS.version)
        self.assertIn("chan", result["modules"])
        self.assertIn("supply", result["modules"]["vpa"])
        self.assertIn("demand", result["modules"]["vpa"])
        self.assertIn("trend", result["modules"])
        self.assertIn("decision", result["gates"])
        self.assertEqual(result["hash"], PARAMS.params_hash())
        self.assertIn("advice", result)
        self.assertIn(result["advice"]["tone"], ("positive", "caution", "neutral", "negative", "unknown"))
        for module in ("chan", "vpa", "trend"):
            self.assertGreaterEqual(result["modules"][module]["score"], 0)
            self.assertLessEqual(result["modules"][module]["score"], 100)


if __name__ == "__main__":
    unittest.main()
