"""M3 聚类 bootstrap 测试（纯计算）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.metrics import cluster_bootstrap_ci


class TestClusterBootstrap(unittest.TestCase):
    def test_insufficient_samples(self):
        out = cluster_bootstrap_ci([0.01] * 5, ["a"] * 5)
        self.assertEqual(out["status"], "insufficient_samples")

    def test_insufficient_clusters(self):
        out = cluster_bootstrap_ci([0.01] * 20, ["a"] * 10 + ["b"] * 10)
        self.assertEqual(out["status"], "insufficient_samples")
        self.assertEqual(out["clusters"], 2)

    def test_ci_brackets_point_estimate(self):
        values = [0.01 * (i % 7) - 0.02 for i in range(60)]
        clusters = [f"m{i // 10}" for i in range(60)]
        out = cluster_bootstrap_ci(values, clusters)
        self.assertEqual(out["status"], "available")
        self.assertEqual(out["clusters"], 6)
        self.assertLessEqual(out["ci_low"], out["point"])
        self.assertGreaterEqual(out["ci_high"], out["point"])

    def test_cluster_correlation_widens_interval(self):
        """同一簇内高度相关时，按簇重抽样的区间应明显宽于 iid 假设。"""
        values = []
        clusters = []
        for month in range(8):
            burst = 0.05 if month % 2 == 0 else -0.05
            for _ in range(10):
                values.append(burst)
                clusters.append(f"m{month}")
        clustered = cluster_bootstrap_ci(values, clusters)
        self.assertEqual(clustered["status"], "available")
        width = clustered["ci_high"] - clustered["ci_low"]
        self.assertGreater(width, 0.05)

    def test_deterministic_seed(self):
        values = [0.01 * (i % 5) for i in range(40)]
        clusters = [f"m{i // 8}" for i in range(40)]
        a = cluster_bootstrap_ci(values, clusters, seed=42)
        b = cluster_bootstrap_ci(values, clusters, seed=42)
        self.assertEqual(a, b)

    def test_custom_statistic(self):
        values = [1.0, -2.0, 3.0, 4.0, -5.0, 6.0, 7.0, -8.0, 9.0, 10.0]
        clusters = [f"m{i}" for i in range(10)]
        out = cluster_bootstrap_ci(values, clusters, statistic=lambda s: max(s))
        self.assertEqual(out["point"], 10.0)

    def test_none_values_are_dropped(self):
        values = [0.01] * 12 + [None, None]
        clusters = [f"m{i}" for i in range(14)]
        out = cluster_bootstrap_ci(values, clusters)
        self.assertEqual(out["samples"], 12)


if __name__ == "__main__":
    unittest.main()
