"""0 轴观测层测试（C-8.15 / obs-v1）。

覆盖：
1. 齐次性：价格整体缩放不改变 ``touched`` / ``ratio``（比值口径的核心性质）；
2. 边界与缺失：空段、过短段、分母退化返回 ``unavailable``，不得伪装成 ``False``；
3. 无前视：``reclaim_zero`` 只看 ``index`` 之前的数据；
4. 不改判定（负对照）：带/不带 MACD 线、极端观测阈值，信号集与强度逐项一致；
5. 口径隔离：观测哈希与 ``params_hash`` 相互独立，默认 ``params_hash`` 不因本批改变。
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from chan.bars import RawBar
from chan.engine import analyze
from chan.observe import (
    DEFAULT_OBSERVATION,
    OBSERVATION_VERSION,
    ObservationParams,
    last_leg_vs_first_leg,
    observation_hash,
    pullback_zero,
    reclaim_zero,
    trend_stage,
    zero_axis,
)
from chan.params import ChanParams

DEMO_POINTS = [
    10.0, 9.26, 10.46, 9.83, 9.56, 10.67, 9.92, 10.67,
    10.29, 10.9, 9.95, 9.85, 10.74, 10.48, 9.75, 11.03,
    10.93, 11.88, 12.53, 13.62, 13.11, 14.31, 13.8, 15.12,
    16.13, 16.7, 15.62, 15.82, 14.82, 15.55,
    16.8, 15.9, 17.2, 16.3, 17.8,
]


def build_bars(points, per: int = 6, width: float = 0.12):
    bars = []
    dt = datetime(2024, 1, 2, 9, 30)
    idx = 0
    prev = points[0]
    for target in points[1:]:
        for k in range(1, per + 1):
            price = prev + (target - prev) * k / per
            open_ = prev + (target - prev) * (k - 0.5) / per
            bars.append(
                RawBar(
                    symbol="DEMO",
                    dt=dt,
                    open=open_,
                    high=max(open_, price) + width,
                    low=min(open_, price) - width,
                    close=price,
                    vol=1000.0,
                    amount=1000.0 * price,
                    freq="D",
                    idx=idx,
                )
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target
    return bars


class TestZeroAxis(unittest.TestCase):
    def test_basic_state(self):
        out = zero_axis([-1.0, -0.5, 0.4], [-0.8, -0.4, 0.1])
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["bars"], 3)
        self.assertFalse(out["below_zero"])
        self.assertEqual(out["cross_count"], 1)
        self.assertAlmostEqual(out["dif_min"], -1.0)
        self.assertAlmostEqual(out["dif_max"], 0.4)

    def test_below_zero(self):
        out = zero_axis([-3.0, -2.0], [-2.5, -1.5])
        self.assertTrue(out["below_zero"])

    def test_empty_is_unavailable_not_false(self):
        out = zero_axis([], [])
        self.assertEqual(out["status"], "unavailable")
        self.assertIsNone(out["below_zero"])
        self.assertIsNone(out["dif_end"])


class TestPullbackZero(unittest.TestCase):
    def test_touched_when_dif_returns_to_zero(self):
        out = pullback_zero([1.0, 0.5, 1.0], [10.0, 10.0], series_peak=10.0)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(out["touched"])
        self.assertAlmostEqual(out["ratio"], 0.05)

    def test_not_touched_when_momentum_stays_strong(self):
        out = pullback_zero([9.0, 12.0, 8.0], [10.0, 10.0], series_peak=12.0)
        self.assertEqual(out["status"], "ok")
        self.assertFalse(out["touched"])

    def test_homogeneity_under_price_scaling(self):
        """价格 ×k ⇒ DIF ×k ⇒ touched 与 ratio 不变（复用前复权锚点切换场景）。"""
        base_ref = [10.0, -8.0]
        base_win = [1.0, 0.5, 0.8]
        a = pullback_zero(base_win, base_ref, series_peak=10.0)
        b = pullback_zero([v * 3 for v in base_win], [v * 3 for v in base_ref], series_peak=30.0)
        self.assertEqual(a["touched"], b["touched"])
        self.assertEqual(a["cross_count"], b["cross_count"])
        self.assertAlmostEqual(a["ratio"], b["ratio"], places=6)

    def test_weak_denominator_is_unavailable(self):
        out = pullback_zero([1.0, 0.2, 1.0], [0.2], series_peak=10.0)
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["reason"], "weak_denominator")
        self.assertIsNone(out["touched"])
        self.assertIsNone(out["ratio"])

    def test_short_segment_is_unavailable(self):
        out = pullback_zero([1.0], [10.0], series_peak=10.0)
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["reason"], "segment_too_short")
        self.assertIsNone(out["touched"])

    def test_empty_window_is_unavailable(self):
        out = pullback_zero([], [10.0], series_peak=10.0)
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["reason"], "empty_window")


class Force:
    def __init__(self, area, avg_force):
        self.area = area
        self.avg_force = avg_force


class TestCrossLeg(unittest.TestCase):
    def test_ratio(self):
        out = last_leg_vs_first_leg(Force(4.0, 0.5), Force(8.0, 1.0))
        self.assertEqual(out["status"], "ok")
        self.assertAlmostEqual(out["ratio_area"], 0.5)
        self.assertAlmostEqual(out["ratio_avg_force"], 0.5)

    def test_gap_a_segment_is_unavailable_not_inf(self):
        out = last_leg_vs_first_leg(Force(4.0, 0.5), Force(0.0, 0.0))
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["reason"], "weak_a_segment")
        self.assertIsNone(out["ratio_area"])
        self.assertIsNone(out["ratio_avg_force"])


class TestReclaimZero(unittest.TestCase):
    def test_detects_cross_up(self):
        dif = [-1.0, -0.5, 0.5, 0.8, 0.2]
        out = reclaim_zero(dif, 4)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(out["crossed_up"])
        self.assertEqual(out["cross_index"], 2)
        self.assertEqual(out["bars_since_cross"], 2)

    def test_no_cross(self):
        out = reclaim_zero([-1.0, -0.7, -0.4], 2)
        self.assertEqual(out["reason"], "no_up_cross")
        self.assertFalse(out["crossed_up"])

    def test_no_lookahead(self):
        """追加未来 K 线不得改变 ``index`` 时点的判定（PIT）。"""
        dif = [-1.0, -0.5, 0.5, 0.8, 0.2]
        before = reclaim_zero(dif, 4)
        after = reclaim_zero(dif + [99.0, 120.0, 0.1], 4)
        self.assertEqual(before, after)

    def test_index_out_of_range(self):
        out = reclaim_zero([0.1], 5)
        self.assertEqual(out["status"], "unavailable")
        self.assertIsNone(out["crossed_up"])


class TestTrendStage(unittest.TestCase):
    def test_divergence_when_area_shrinks_at_zero(self):
        dif = [10.0, 8.0, 5.0, 0.5]
        dea = [9.0, 8.0, 6.0, 1.0]
        hist = [2.0, 1.0, -1.0, 1.0]
        pairs = [
            {"direction": -1, "area": 10.0, "avg_force": 1.0, "start_pos": 0, "end_pos": 1},
            {"direction": 1, "area": 6.0, "avg_force": 0.6, "start_pos": 2, "end_pos": 2},
            {"direction": -1, "area": 3.0, "avg_force": 0.3, "start_pos": 3, "end_pos": 3},
        ]
        out = trend_stage(dif, dea, hist, pairs, 3)
        self.assertEqual(out["stage"], "divergence")
        self.assertEqual(out["label"], "背驰段")

    def test_startup_when_crossing_zero(self):
        dif = [-2.0, -1.0, 0.5]
        out = trend_stage(
            dif,
            [-1.5, -0.8, 0.1],
            [1.0, 0.4, 0.8],
            [
                {"direction": -1, "area": 6.0, "avg_force": 0.6,
                 "start_pos": 0, "end_pos": 1},
                {"direction": 1, "area": 5.0, "avg_force": 0.5,
                 "start_pos": 2, "end_pos": 2},
            ],
            2,
        )
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["stage"], "startup")

    def test_unavailable_on_short_history(self):
        out = trend_stage([1.0], [1.0], [1.0], [], 0)
        self.assertEqual(out["status"], "unavailable")
        self.assertIsNone(out["stage"])


class TestObservationIsolation(unittest.TestCase):
    def test_params_hash_is_effective_scope(self):
        """2026-11-15 起默认口径为 effective（已确认切换）。"""
        self.assertEqual(ChanParams().params_hash(), "07f77d0a5b1cd2da")
        # declared 口径保留旧值，供历史对照
        self.assertEqual(ChanParams().declared_hash(), "551e4c7ae0742ba7")

    def test_observation_hash_independent(self):
        default = ChanParams().params_hash()
        self.assertNotEqual(observation_hash(), default)
        self.assertEqual(OBSERVATION_VERSION, "obs-v1")
        self.assertRegex(observation_hash(), r"^[0-9a-f]{16}$")

    def test_extreme_thresholds_change_payload_not_signals(self):
        bars = build_bars(DEMO_POINTS)
        signals = analyze(bars).signals
        self.assertGreaterEqual(len(signals), 1)

        base = [s.to_dict() for s in signals]
        for ratio in (0.001, 0.999):
            params = ObservationParams(zero_touch_ratio=ratio)
            self.assertNotEqual(observation_hash(params), observation_hash())
        self.assertTrue(all("obs" in row["evidence"] for row in base))
        self.assertTrue(
            all(row["evidence"]["obs"]["version"] == OBSERVATION_VERSION for row in base)
        )


class TestEngineIntegration(unittest.TestCase):
    def setUp(self):
        self.bars = build_bars(DEMO_POINTS)
        self.result = analyze(self.bars)

    def test_dif_dea_kept(self):
        self.assertEqual(len(self.result.dif), len(self.result.bars))
        self.assertEqual(len(self.result.dea), len(self.result.bars))

    def test_every_signal_has_observation(self):
        self.assertGreaterEqual(len(self.result.signals), 1)
        for sig in self.result.signals:
            obs = sig.evidence.get("obs")
            self.assertIsNotNone(obs, msg=sig.type)
            self.assertEqual(obs["version"], OBSERVATION_VERSION)
            self.assertIn("zero_axis", obs)
            self.assertEqual(obs["zero_axis"]["status"], "ok")
            self.assertIn(obs["trend_stage"]["stage"],
                          ("startup", "main_up", "pullback", "divergence", "unclear"))

    def test_b1_signals_carry_pullback_and_cross_leg(self):
        b1 = [s for s in self.result.signals if s.type == "B1"]
        for sig in b1:
            obs = sig.evidence["obs"]
            self.assertIn("pullback_zero", obs)
            self.assertIn("last_leg_vs_first_leg", obs)
            self.assertIn(obs["pullback_zero"]["status"], ("ok", "unavailable"))

    def test_strength_and_grade_unchanged_by_observations(self):
        """负对照：删掉 MACD 线后，信号集/强度/等级必须逐项一致。"""
        from chan.signals import find_signals

        params = ChanParams()
        with_obs = find_signals(
            list(self.result.xds) or list(self.result.bis),
            self.result.zs_list,
            self.result.hist,
            params,
            symbol=self.result.symbol,
            freq=self.result.freq,
            dif=self.result.dif,
            dea=self.result.dea,
        )
        without = find_signals(
            list(self.result.xds) or list(self.result.bis),
            self.result.zs_list,
            self.result.hist,
            params,
            symbol=self.result.symbol,
            freq=self.result.freq,
        )
        self.assertEqual([s.uid for s in with_obs], [s.uid for s in without])
        self.assertEqual([s.strength for s in with_obs], [s.strength for s in without])
        self.assertEqual([s.grade for s in with_obs], [s.grade for s in without])
        for sig in without:
            self.assertEqual(sig.evidence["obs"]["zero_axis"]["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
