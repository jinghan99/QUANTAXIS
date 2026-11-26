"""M5：池化概率核心测试（纯计算）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.board import (
    assign_boards,
    bucket_key,
    classify_board,
    pooled_probability,
    resolve_probability,
    score_candidate,
)


def record(signal_type="B1", stage="pullback", below_zero=True, touched=True, ret=0.02):
    return {
        "signal_type": signal_type,
        "stage": stage,
        "below_zero": below_zero,
        "touched": touched,
        "return": ret,
    }


class TestBucketKey(unittest.TestCase):
    def test_missing_values_are_unknown_not_default(self):
        key = bucket_key({"signal_type": "B1", "stage": None})
        self.assertEqual(key["stage"], "unknown")
        self.assertEqual(key["below_zero"], "unknown")
        self.assertEqual(key["signal_type"], "B1")


class TestPooled(unittest.TestCase):
    def test_base_and_bucket_statistics(self):
        records = [record(ret=0.05) for _ in range(30)] + [record(ret=-0.02) for _ in range(10)]
        pooled = pooled_probability(records, min_samples=20)
        self.assertEqual(pooled["base"]["sample_size"], 40)
        self.assertAlmostEqual(pooled["base"]["up_probability"], 0.75)
        bucket = pooled["buckets"]["B1|pullback|True|True"]
        self.assertEqual(bucket["basis"], "full_bucket")
        self.assertEqual(bucket["sample_size"], 40)
        self.assertTrue(0 <= bucket["up_interval_95"][0] <= bucket["up_probability"])

    def test_insufficient_bucket_is_explicit(self):
        records = [record(ret=0.01) for _ in range(5)]
        pooled = pooled_probability(records, min_samples=20)
        bucket = pooled["buckets"]["B1|pullback|True|True"]
        self.assertEqual(bucket["basis"], "insufficient_samples")

    def test_resolve_falls_back_to_type_then_base(self):
        records = [record(ret=0.03) for _ in range(25)]
        pooled = pooled_probability(records, min_samples=20)
        # 桶样本不足 → 类型
        sparse = record(stage="startup")
        resolved = resolve_probability(sparse, pooled, min_samples=20)
        self.assertEqual(resolved["basis"], "signal_type")

        # 连类型样本也不足 → 基准
        thin = pooled_probability([record(ret=0.01) for _ in range(3)], min_samples=20)
        resolved_base = resolve_probability(record(), thin, min_samples=20)
        self.assertEqual(resolved_base["basis"], "base_rate")
        self.assertEqual(resolved_base["status"], "available")

    def test_edge_is_relative_to_base(self):
        records = [record(ret=0.05) for _ in range(30)] + [record(ret=-0.05) for _ in range(30)]
        pooled = pooled_probability(records, min_samples=20)
        resolved = resolve_probability(record(), pooled, min_samples=20)
        self.assertAlmostEqual(
            resolved["edge"],
            round(resolved["up_probability"] - pooled["base"]["up_probability"], 6),
        )

    def test_no_records_is_unavailable(self):
        pooled = pooled_probability([], min_samples=20)
        self.assertEqual(pooled["base"]["status"], "insufficient_samples")


class TestScoring(unittest.TestCase):
    """买入榜 / 观察榜打分与分档。"""

    def _item(self, **kwargs):
        base = {
            "signal_type": "B1", "edge": 0.10, "sample_size": 120,
            "touched": True, "below_zero": True,
        }
        base.update(kwargs)
        return base

    def test_parts_sum_to_score(self):
        scored = score_candidate(self._item())
        self.assertAlmostEqual(
            scored["score"], round(sum(scored["parts"].values()), 2), places=2
        )
        self.assertLessEqual(scored["score"], 100)

    def test_strong_signal_is_buy(self):
        scored = score_candidate(self._item())
        self.assertGreaterEqual(scored["score"], 65)
        self.assertEqual(classify_board(scored["score"]), "buy")

    def test_weak_signal_is_reject(self):
        weak = {"signal_type": "B3", "edge": -0.20, "sample_size": 0,
                "touched": False, "below_zero": False}
        scored = score_candidate(weak)
        self.assertEqual(classify_board(scored["score"]), "reject")

    def test_boundary_values(self):
        self.assertEqual(classify_board(65.0), "buy")
        self.assertEqual(classify_board(64.99), "watch")
        self.assertEqual(classify_board(50.0), "watch")
        self.assertEqual(classify_board(49.99), "reject")

    def test_buy_threshold_must_exceed_watch(self):
        with self.assertRaises(ValueError):
            classify_board(80, buy_min=50, watch_min=50)
        with self.assertRaises(ValueError):
            classify_board(80, buy_min=40, watch_min=60)

    def test_type_and_structure_affect_score(self):
        strong = score_candidate(self._item())
        weak = score_candidate(self._item(touched=False, below_zero=False))
        self.assertGreater(strong["score"], weak["score"])


class TestAssignBoards(unittest.TestCase):
    """方案 A：当日分位分档 + 绝对下限。"""

    def _items(self, n=40):
        out = []
        for i in range(n):
            out.append({
                "security_id": f"SH{600000 + i}",
                "score": 100 - i,          # 严格降序
                "edge": 0.05 if i < 30 else -0.01,
                "sample_size": 100,
            })
        return out

    def test_percentile_split(self):
        res = assign_boards(self._items(40))
        self.assertEqual(res["basis"], "percentile")
        self.assertEqual(res["counts"]["buy"], 4)      # 前 10%
        self.assertGreaterEqual(res["counts"]["watch"], 8)  # 前 30% 剩余
        boards = {i["security_id"]: i["board"] for i in res["items"]}
        buy_scores = [i["score"] for i in res["items"] if i["board"] == "buy"]
        watch_scores = [i["score"] for i in res["items"] if i["board"] == "watch"]
        self.assertTrue(buy_scores and watch_scores)
        self.assertGreaterEqual(min(buy_scores), max(watch_scores))

    def test_negative_edge_is_rejected(self):
        res = assign_boards(self._items(40))
        rejected = [i for i in res["items"] if i["edge"] <= 0]
        self.assertEqual(rejected, [])

    def test_small_sample_cannot_be_buy(self):
        items = self._items(40)
        for item in items[:4]:
            item["sample_size"] = 5
        res = assign_boards(items)
        buys = [i for i in res["items"] if i["board"] == "buy"]
        self.assertTrue(all(i["sample_size"] >= 20 for i in buys))

    def test_small_pool_falls_back_to_absolute(self):
        res = assign_boards(self._items(5))
        self.assertEqual(res["basis"], "absolute")
        self.assertTrue(all(i["board"] in ("buy", "watch") for i in res["items"]))

    def test_invalid_quantiles(self):
        with self.assertRaises(ValueError):
            assign_boards(self._items(40), buy_quantile=0.5, watch_quantile=0.3)


if __name__ == "__main__":
    unittest.main()
