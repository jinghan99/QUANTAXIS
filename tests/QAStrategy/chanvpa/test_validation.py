"""三评分验证纯函数测试。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chanvpa.validation import quintile_means, spearman, summarize


class SpearmanTests(unittest.TestCase):
    def test_monotonic_and_inverse(self):
        self.assertAlmostEqual(spearman([(1, 1), (2, 2), (3, 3)]), 1.0)
        self.assertAlmostEqual(spearman([(1, 3), (2, 2), (3, 1)]), -1.0)

    def test_insufficient(self):
        self.assertIsNone(spearman([(1, 1), (2, 2)]))


class QuintileTests(unittest.TestCase):
    def test_monotonic_returns(self):
        records = [{"composite": index, "return": index / 100} for index in range(20)]
        rows = quintile_means(records)
        self.assertEqual(len(rows), 5)
        means = [row["mean_return"] for row in rows]
        self.assertEqual(means, sorted(means))

    def test_insufficient(self):
        self.assertEqual(quintile_means([{"composite": 1, "return": 0.1}]), [])


class SummarizeTests(unittest.TestCase):
    def test_reports_ic_and_status(self):
        records = [
            {"composite": index, "chan": index, "supply": index,
             "demand": index, "trend": index, "return": index / 100}
            for index in range(10)
        ]
        result = summarize(records)
        self.assertEqual(result["sample_size"], 10)
        self.assertEqual(result["ic"]["composite"], 1.0)
        self.assertEqual(result["validation_status"], "in_sample_descriptive_not_out_of_sample")

    def test_missing_scores_are_excluded(self):
        result = summarize([{"composite": None, "return": 0.1}])
        self.assertEqual(result["sample_size"], 1)
        self.assertIsNone(result["ic"]["composite"])


if __name__ == "__main__":
    unittest.main()
