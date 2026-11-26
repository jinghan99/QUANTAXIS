"""笔级量价聚合测试（纯计算）。"""
from __future__ import annotations

from datetime import datetime, time
from types import SimpleNamespace
import unittest

from . import _bootstrap  # noqa: F401
from ._fixtures import make_features
from QUANTAXIS.QAIndicator.chanvpa.legs import LegUnavailable, build_leg_profile


def bi(direction, start_day, end_day, high, low, start_price, end_price):
    return SimpleNamespace(
        direction=direction,
        sdt=datetime.combine(start_day, time.min),
        edt=datetime.combine(end_day, time.min),
        high=high,
        low=low,
        start_price=start_price,
        end_price=end_price,
    )


class LegProfileTests(unittest.TestCase):
    def setUp(self):
        # 10 天上涨（1000 股/天，实体 0.20），6 天回调（400 股/天，实体递减）
        closes = [10.0 + 0.1 * index for index in range(10)]
        closes += [10.9 - 0.03 * index for index in range(1, 7)]
        volumes = [1000.0] * 10 + [400.0] * 6
        bodies = [0.2] * 10 + [0.2, 0.16, 0.12, 0.08, 0.06, 0.04]
        self.features = make_features(closes, volumes=volumes, bodies=bodies)
        self.index = {day: index for index, day in enumerate(self.features["date"])}
        self.up = bi(1, self.features["date"].iloc[0], self.features["date"].iloc[9],
                     11.0, 9.9, 10.0, 10.9)
        self.pullback = bi(-1, self.features["date"].iloc[10], self.features["date"].iloc[15],
                           10.9, 10.7, 10.9, 10.72)

    def test_up_leg_volume_and_return(self):
        profile = build_leg_profile(self.up, self.features, self.index)
        self.assertEqual(profile.bar_count, 10)
        self.assertAlmostEqual(profile.volume_mean, 1000.0)
        self.assertGreater(profile.return_pct, 0.05)
        self.assertAlmostEqual(profile.high, 11.0)
        self.assertAlmostEqual(profile.low, 9.9)

    def test_pullback_body_shrinks(self):
        profile = build_leg_profile(self.pullback, self.features, self.index)
        self.assertEqual(profile.bar_count, 6)
        self.assertAlmostEqual(profile.volume_mean, 400.0)
        self.assertIsNotNone(profile.body_shrink_ratio)
        self.assertLess(profile.body_shrink_ratio, 0.9)

    def test_volume_ratio_between_legs(self):
        up = build_leg_profile(self.up, self.features, self.index)
        pull = build_leg_profile(self.pullback, self.features, self.index)
        self.assertAlmostEqual(pull.volume_mean / up.volume_mean, 0.4)

    def test_missing_endpoint_raises(self):
        broken = bi(1, self.features["date"].iloc[0], self.features["date"].iloc[-1],
                    11.0, 9.9, 10.0, 10.9)
        broken.edt = datetime(2030, 1, 1)
        with self.assertRaises(LegUnavailable):
            build_leg_profile(broken, self.features, self.index)

    def test_reversed_endpoints_raise(self):
        broken = bi(1, self.features["date"].iloc[5], self.features["date"].iloc[2],
                    11.0, 9.9, 10.0, 10.9)
        with self.assertRaises(LegUnavailable):
            build_leg_profile(broken, self.features, self.index)


if __name__ == "__main__":
    unittest.main()
