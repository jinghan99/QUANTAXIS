"""漏斗建议卡：确定性档位、价位、风险与历史回放（合成数据，不连库）。"""

from __future__ import annotations

import pathlib
import sys
import types
import unittest

_ROOT = pathlib.Path(__file__).resolve().parents[3]
if "QUANTAXIS" not in sys.modules:
    _pkg = types.ModuleType("QUANTAXIS")
    _pkg.__path__ = [str(_ROOT / "QUANTAXIS")]  # type: ignore[attr-defined]
    sys.modules["QUANTAXIS"] = _pkg

from QUANTAXIS.QAStrategy.funnel.advice import (DISCLAIMER, TIER_AVOID,
                                                TIER_BUY, TIER_WATCH,
                                                advice_hash, build_card,
                                                classify, replay_for)
from QUANTAXIS.QAStrategy.funnel.advice_service import FunnelAdviceService

RUN = {
    "run_id": "r1", "status": "partial", "parameter_version": "qa_funnel_research_v1",
    "parameters": {"as_of_date": "2026-12-03", "target_date": "2026-12-04"},
}
BARS = [
    {"date": "2026-12-02", "open": 33.0, "high": 34.0, "low": 32.5, "close": 33.8},
    {"date": "2026-12-03", "open": 34.0, "high": 36.0, "low": 33.9, "close": 35.40},
]


def candidate(signal="buy", rr=2.24, extended=12.0, plan=True):
    technical = {"rr_ratio": rr, "price_vs_ma20": extended, "atr": 2.848,
                 "ma20": 28.86, "support_1": 33.20, "resistance_1": 36.0, "adx": 44.7}
    details = {
        "technical": technical,
        "adjusted_price_plan": ({"entry_price": 34.87, "stop_loss": 28.28,
                                 "target_price": 49.64} if plan else {}),
        "executable_price_plan": {"entry_price": 35.0, "stop_loss": 28.4,
                                  "target_price": 49.8},
        "risk_level": "medium",
    }
    return {
        "security_id": "SZ:301190", "name": "善水科技", "signal": signal,
        "scores": {"total": 78.75, "probability": 65.96, "final_rank": 76.32},
        "reasons": ["buy_eligible", "sector: 化工"], "details": details,
    }


class ClassifyTests(unittest.TestCase):
    def test_buy_when_plan_and_rr_ok(self):
        tier, reasons = classify(candidate())
        self.assertEqual(tier, TIER_BUY)
        self.assertTrue(any("风险收益比" in reason for reason in reasons))

    def test_watch_when_rr_low(self):
        self.assertEqual(classify(candidate(rr=1.2))[0], TIER_WATCH)

    def test_watch_when_overextended(self):
        tier, reasons = classify(candidate(extended=25.0))
        self.assertEqual(tier, TIER_WATCH)
        self.assertTrue(any("追高" in reason for reason in reasons))

    def test_watch_when_plan_missing(self):
        self.assertEqual(classify(candidate(plan=False))[0], TIER_WATCH)

    def test_watch_signal_and_avoid_skip(self):
        self.assertEqual(classify(candidate(signal="watch"))[0], TIER_WATCH)
        self.assertEqual(classify(candidate(signal="skip"))[0], TIER_AVOID)


class CardTests(unittest.TestCase):
    def test_card_contains_levels_and_risk_disclosure(self):
        card = build_card(security_id="SZ:301190", name="善水科技", run=RUN,
                          candidate=candidate(), bars=BARS)
        self.assertEqual(card["tier"], TIER_BUY)
        self.assertEqual(card["plan"]["entry_price"], 34.87)
        self.assertEqual(card["plan"]["entry_low"], 34.7)
        self.assertEqual(card["plan"]["entry_high"], 35.04)
        self.assertEqual(card["plan"]["stop_loss"], 28.28)
        self.assertEqual(card["plan"]["target_price"], 49.64)
        self.assertAlmostEqual(card["plan"]["position_pct"], 5.3, places=1)
        self.assertEqual(card["close"], 35.40)
        self.assertTrue(any("partial" in risk for risk in card["risks"]))
        self.assertTrue(any("新闻" in risk for risk in card["risks"]))
        self.assertEqual(card["disclaimer"], DISCLAIMER)
        self.assertEqual(card["data_quality"]["news"], "unavailable")

    def test_advice_hash_is_stable_and_sensitive(self):
        card = build_card(security_id="SZ:301190", name="善水科技", run=RUN,
                          candidate=candidate(), bars=BARS)
        self.assertEqual(advice_hash(card), advice_hash(card))
        changed = build_card(security_id="SZ:301190", name="善水科技", run=RUN,
                             candidate=candidate(rr=3.0), bars=BARS)
        self.assertNotEqual(advice_hash(card), advice_hash(changed))


def bar(day, open_, high, low, close):
    return {"date": day, "open": open_, "high": high, "low": low, "close": close}


class ReplayTests(unittest.TestCase):
    def history(self):
        first = {"run": {"parameters": {"as_of_date": "2026-01-02"}},
                 "candidate": candidate()}
        second = {"run": {"parameters": {"as_of_date": "2026-01-06"}},
                  "candidate": candidate()}
        return [first, second]

    def test_target_and_stop_results(self):
        bars = [
            bar("2026-01-02", 34.0, 35.0, 33.9, 34.5),
            bar("2026-01-05", 34.8, 35.6, 34.2, 35.2),
            bar("2026-01-06", 35.2, 50.0, 35.0, 49.0),
            bar("2026-01-07", 34.8, 35.0, 28.0, 29.0),
            bar("2026-01-08", 29.0, 29.5, 28.5, 28.8),
        ]
        result = replay_for(self.history(), bars)
        self.assertEqual(result["samples"], 2)
        self.assertEqual(result["win_rate_pct"], 50.0)
        self.assertEqual([trade["result"] for trade in result["trades"]],
                         ["target", "stop"])

    def test_insufficient_samples(self):
        bars = [
            bar("2026-01-02", 34.0, 35.0, 33.9, 34.5),
            bar("2026-01-05", 34.8, 35.6, 34.2, 35.2),
        ]
        result = replay_for(self.history()[:1], bars)
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["status"], "insufficient_samples")

    def test_empty_history(self):
        result = replay_for([], [])
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["samples"], 0)


class FakeInputs:
    def resolve(self, security_id, run_id=None):
        return RUN, candidate()

    def bars(self, security_id, as_of=None, limit=600):
        return {"snapshot_id": "dev-qfq-canonical", "bars": BARS,
                "first_date": BARS[0]["date"], "last_date": BARS[-1]["date"],
                "count": len(BARS)}

    def history(self, security_id, limit=20):
        return []


class ServiceTests(unittest.TestCase):
    def test_card_without_history_marks_replay_unavailable(self):
        card = FunnelAdviceService(FakeInputs()).card("SZ:301190")
        self.assertEqual(card["replay"]["status"], "unavailable")
        self.assertEqual(card["tier"], TIER_BUY)
        self.assertEqual(card["bars"]["snapshot_id"], "dev-qfq-canonical")


if __name__ == "__main__":
    unittest.main()
