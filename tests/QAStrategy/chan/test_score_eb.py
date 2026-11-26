"""Wave 5：经验贝叶斯评分与买入榜名额上限测试。"""
from __future__ import annotations

import random
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.board import (
    assign_boards,
    resolve_probability,
    score_candidate,
    score_candidate_eb,
)


def item(**kwargs):
    base = {
        "security_id": "SH600000",
        "signal_type": "B1",
        "sample_size": 100,
        "up_probability": 0.7,
        "base_rate": 0.5,
        "edge": 0.2,
    }
    base.update(kwargs)
    return base


class TestScoreCandidateEb(unittest.TestCase):
    def test_unavailable_without_base_rate(self):
        rep = score_candidate_eb({"sample_size": 50, "up_probability": 0.6})
        self.assertIsNone(rep["score"])
        self.assertEqual(rep["status"], "unavailable")

    def test_unavailable_without_samples(self):
        rep = score_candidate_eb(item(sample_size=0))
        self.assertIsNone(rep["score"])

    def test_score_above_50_when_up_rate_above_base(self):
        rep = score_candidate_eb(item())
        self.assertEqual(rep["status"], "available")
        self.assertGreater(rep["score"], 50.0)

    def test_score_below_50_when_up_rate_below_base(self):
        rep = score_candidate_eb(item(up_probability=0.4))
        self.assertLess(rep["score"], 50.0)

    def test_more_samples_strengthen_signal(self):
        few = score_candidate_eb(item(sample_size=5))["score"]
        many = score_candidate_eb(item(sample_size=300))["score"]
        self.assertGreater(many, few)

    def test_larger_kappa_shrinks_toward_50(self):
        loose = score_candidate_eb(item(), kappa=5)["score"]
        tight = score_candidate_eb(item(), kappa=200)["score"]
        self.assertGreater(loose, tight)
        self.assertGreater(tight, 50.0)

    def test_structure_fields_ignored(self):
        plain = score_candidate_eb(item())
        with_struct = score_candidate_eb(item(touched=True, below_zero=True))
        self.assertEqual(plain["score"], with_struct["score"])

    def test_legacy_score_still_uses_structure(self):
        plain = score_candidate(item())["score"]
        with_struct = score_candidate(item(touched=True, below_zero=True))["score"]
        self.assertGreater(with_struct, plain)

    def test_resolve_probability_exposes_base_rate(self):
        pooled = {
            "base": {"up_probability": 0.55, "status": "available", "sample_size": 100},
            "by_type": {"B1": {"up_probability": 0.6, "status": "available",
                               "sample_size": 40}},
            "buckets": {},
            "min_samples": 20,
        }
        rep = resolve_probability({"signal_type": "B1"}, pooled)
        self.assertEqual(rep["base_rate"], 0.55)
        self.assertAlmostEqual(rep["edge"], 0.05, places=6)


class TestMaxBuyCap(unittest.TestCase):
    def _items(self, n, seed=7):
        rng = random.Random(seed)
        return [
            {"security_id": f"SH{600000 + i}", "score": rng.uniform(40, 90),
             "edge": 0.1, "sample_size": 50}
            for i in range(n)
        ]

    def test_cap_limits_buy_board(self):
        items = self._items(400)
        capped = assign_boards(items, max_buy=20)
        self.assertLessEqual(capped["counts"]["buy"], 20)
        uncapped = assign_boards(items)
        self.assertGreater(uncapped["counts"]["buy"], 20)
        self.assertEqual(capped["cutoffs"]["max_buy"], 20)

    def test_cap_zero_keeps_percentile(self):
        items = self._items(100)
        rep = assign_boards(items, max_buy=0)
        self.assertEqual(rep["counts"]["buy"], 10)

    def test_capped_items_sorted_by_score(self):
        rep = assign_boards(self._items(120), max_buy=20)
        scores = [row["score"] for row in rep["items"] if row["board"] == "buy"]
        self.assertEqual(scores, sorted(scores, reverse=True))


if __name__ == "__main__":
    unittest.main()
