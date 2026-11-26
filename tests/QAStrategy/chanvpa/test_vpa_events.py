"""VPA 事件适配测试（纯计算；验证复用现有规则而非第二套实现）。"""
from __future__ import annotations

import math
import unittest
from datetime import date, timedelta

import pandas as pd

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.vpa.features import calculate_features
from QUANTAXIS.QAStrategy.chanvpa.vpa_events import build_observations
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters


def make_bars(count: int = 90) -> pd.DataFrame:
    records = []
    start = date(2024, 1, 1)
    price = 10.0
    for index in range(count):
        previous = price
        price = 10.0 + 0.05 * index + 0.8 * math.sin(index / 6.0)
        high = max(previous, price) + 0.06
        low = min(previous, price) - 0.06
        volume = 1000.0 * (1.6 if index % 17 == 0 else 1.0)
        records.append({
            "date": start + timedelta(days=index),
            "security_id": "SH:600000",
            "open": previous,
            "high": high,
            "low": low,
            "close": price,
            "volume": volume,
            "amount": volume * price,
        })
    return pd.DataFrame.from_records(records)


class BuildObservationsTests(unittest.TestCase):
    def setUp(self):
        self.params = VPAParameters.load()
        self.features = calculate_features(make_bars(), self.params)

    def test_returns_typed_observations(self):
        observations = build_observations(self.features, self.params)
        self.assertIsInstance(observations, tuple)
        for item in observations:
            self.assertTrue(item.kind)
            self.assertIsInstance(item.observed_on, date)
            self.assertGreaterEqual(item.index, 0)
            self.assertIn(item.direction, ("bullish", "bearish", "neutral"))

    def test_deterministic(self):
        first = build_observations(self.features, self.params)
        second = build_observations(self.features, self.params)
        self.assertEqual(
            [(item.kind, item.observed_on) for item in first],
            [(item.kind, item.observed_on) for item in second],
        )


if __name__ == "__main__":
    unittest.main()
