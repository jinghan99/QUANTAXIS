"""V2.0 评分系统单测（纯计算，不连库）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.score_v2 import (
    MIN_COMPLETENESS,
    build_metrics,
    detect_trend_continuation,
    grade_of,
    score_b2,
    score_b3,
    score_candidate_v2,
)


def make_bars(closes, volumes=None, start=datetime(2025, 1, 1)):
    bars = []
    for i, close in enumerate(closes):
        bars.append(SimpleNamespace(
            dt=start + timedelta(days=i),
            open=close, high=close * 1.01, low=close * 0.99, close=close,
            vol=(volumes[i] if volumes else 1_000_000.0), amount=close * 1e6,
        ))
    return bars


def bi(direction, low, high, sdt, edt):
    return SimpleNamespace(direction=direction, low=low, high=high, sdt=sdt, edt=edt)


def fake_result(bars, kind="下跌", zs_count=2, signals=None):
    n = len(bars)
    zs = SimpleNamespace(zg=bars[-1].close * 1.15, zd=bars[-1].close * 0.95,
                         zz=bars[-1].close, level=1, seg_cnt=3, uid="ZS-1",
                         sdt=bars[-20].dt, edt=bars[-1].dt)
    trend = SimpleNamespace(kind=kind, zs_count=zs_count, zs_list=[zs, zs],
                            sdt=bars[0].dt, edt=bars[-1].dt)
    bis = []
    for i in range(1, 12):
        direction = 1 if i % 2 else -1
        bis.append(bi(direction, bars[i * 5].close * 0.97, bars[i * 5].close * 1.03,
                      bars[i * 5].dt, bars[i * 5 + 3].dt))
    return SimpleNamespace(
        hist=[-1.0] * (n - 1) + [-0.2],
        dif=[-0.5] * (n - 1) + [-0.1],
        trends=[trend],
        zs_list=[zs],
        bis=bis,
        signals=signals or [],
    )


def b1_signal(bars, invalidate=None):
    return SimpleNamespace(
        type="B1", evidence={"zs_uid": "ZS-1"}, dt_confirm=bars[-1].dt,
        price_trigger=bars[-1].close,
        price_invalidate=(invalidate if invalidate is not None else bars[-1].close * 0.95),
        uid="B1-x", strength=0.6,
    )


class TestGrade(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(grade_of(95), "S+")
        self.assertEqual(grade_of(90), "S+")
        self.assertEqual(grade_of(85), "S")
        self.assertEqual(grade_of(75), "A")
        self.assertEqual(grade_of(65), "B")
        self.assertEqual(grade_of(50), "C")
        self.assertEqual(grade_of(49.9), "D")


class TestMinuteData(unittest.TestCase):
    """60 分钟数据必须按实际可用性计分，而不是写死 missing。"""

    def setUp(self):
        # 下跌趋势 + 末端反弹，便于 B1 得分
        closes = [100 - i * 0.4 for i in range(140)] + [50, 49, 48, 49, 50, 51, 52, 53]
        self.bars = make_bars(closes)
        self.result = fake_result(self.bars)

    def _minute(self, up=True):
        count = 60
        base = [10 + (i * 0.01 if up else -i * 0.01) for i in range(count)]
        return make_bars(base)

    def test_missing_minute_reduces_completeness(self):
        metrics = build_metrics(self.result, self.bars, None)
        self.assertFalse(metrics.minute_ready)
        scored = score_candidate_v2(self.result, b1_signal(self.bars), metrics)
        self.assertLess(scored["completeness"], 1.0)

    def test_minute_available_scores_sub_items(self):
        metrics = build_metrics(self.result, self.bars, self._minute(up=True))
        self.assertTrue(metrics.minute_ready)
        scored = score_candidate_v2(self.result, b1_signal(self.bars), metrics)
        self.assertEqual(scored["completeness"], 1.0)
        # 60 分钟向上转折 → 结构项应有 4 分加分
        self.assertGreater(scored["parts"]["structure"]["score"], 8.0)
        self.assertEqual(scored["parts"]["structure"]["status"], "available")


class TestAsOfSlicing(unittest.TestCase):
    def test_metrics_as_of_excludes_future_bars(self):
        closes = [10 + i * 0.1 for i in range(120)]
        bars = make_bars(closes)
        result = fake_result(bars)
        metrics = build_metrics(result, bars, as_of_idx=59)
        self.assertEqual(len(metrics.closes), 60)
        self.assertEqual(metrics.close, bars[59].close)
        self.assertEqual(metrics.as_of_dt, bars[59].dt)
        # 未来 bar 的指标不参与
        self.assertLess(metrics.high120, max(b.close for b in bars))

    def test_b2_parent_after_as_of_is_ignored(self):
        bars = make_bars([10 + i * 0.05 for i in range(120)])
        parent = SimpleNamespace(uid="B1-late", price_trigger=10.0,
                                 price_invalidate=9.0, dt_confirm=bars[100].dt)
        signal = SimpleNamespace(type="B2", evidence={"b1_uid": "B1-late"},
                                 dt_confirm=bars[60].dt, price_trigger=bars[60].close,
                                 price_invalidate=bars[60].close * 0.95, uid="B2-x",
                                 strength=0.6)
        result = fake_result(bars, signals=[parent])
        metrics = build_metrics(result, bars, as_of_idx=60)
        scored = score_candidate_v2(result, signal, metrics)
        self.assertEqual(scored["parts"]["parent"]["status"], "missing")


class TestB2HardFilter(unittest.TestCase):
    def _setup(self, invalidate):
        closes = [10] * 60 + [10 + i * 0.2 for i in range(20)] + [13.8, 13.5, 13.2, 13.4]
        bars = make_bars(closes)
        parent = SimpleNamespace(uid="B1-p", price_trigger=10.0,
                                 price_invalidate=invalidate, dt_confirm=bars[0].dt)
        signal = SimpleNamespace(
            type="B2", evidence={"b1_uid": "B1-p"}, dt_confirm=bars[-1].dt,
            price_trigger=bars[-1].close,
            price_invalidate=bars[-1].close * 0.95, uid="B2-x", strength=0.6,
        )
        result = fake_result(bars, kind="上涨", zs_count=2, signals=[parent])
        return bars, result, signal

    def test_parent_invalidated_is_filtered(self):
        bars, result, signal = self._setup(invalidate=99.0)
        metrics = build_metrics(result, bars)
        scored = score_candidate_v2(result, signal, metrics)
        self.assertTrue(any("一买已失效" in r for r in scored["hard_filter"]["reasons"]))

    def test_no_target_marks_unavailable_not_missing(self):
        bars, result, signal = self._setup(invalidate=9.9)
        # 目标位低于现价 → 无法计算 RR，应标记 unavailable（不是缺数据）
        for zone in result.zs_list:
            zone.zg = bars[-1].close * 0.99
        result.zs_list[0].zg = bars[-1].close * 0.99
        metrics = build_metrics(result, bars)
        metrics.high120 = bars[-1].close * 0.99
        scored = score_candidate_v2(result, signal, metrics)
        self.assertIsNone(scored["risk_reward"])
        self.assertEqual(scored["parts"]["risk_reward"]["status"], "unavailable")

    def test_unavailable_part_does_not_reduce_completeness(self):
        from QUANTAXIS.QAStrategy.chan.score_v2 import _pack

        out = _pack({
            "a": {"score": 0.0, "max": 10.0, "status": "unavailable"},
            "b": {"score": 5.0, "max": 10.0, "status": "available"},
        })
        self.assertEqual(out["completeness"], 1.0)
        self.assertEqual(out["score"], 5.0)

    def test_missing_part_reduces_completeness(self):
        from QUANTAXIS.QAStrategy.chan.score_v2 import _pack

        out = _pack({
            "a": {"score": 0.0, "max": 10.0, "status": "missing"},
            "b": {"score": 5.0, "max": 10.0, "status": "available"},
        })
        self.assertEqual(out["completeness"], 0.5)

    def test_low_rr_is_filtered(self):
        bars, result, signal = self._setup(invalidate=9.9)
        # 目标位贴近现价 + 止损较远 → RR < 1.5
        for zone in result.zs_list:
            zone.zg = bars[-1].close * 1.002
        metrics = build_metrics(result, bars)
        scored = score_candidate_v2(result, signal, metrics)
        reasons = scored["hard_filter"]["reasons"]
        self.assertTrue(any("风险收益比" in r for r in reasons))


class TestB3Filter(unittest.TestCase):
    def test_reenter_zone_is_filtered(self):
        closes = [10] * 80
        bars = make_bars(closes)
        result = fake_result(bars, kind="上涨", zs_count=2)
        result.zs_list[0].zg = 12.0
        result.zs_list[0].zd = 11.0
        signal = SimpleNamespace(
            type="B3", evidence={"zs_uid": "ZS-1"}, dt_confirm=bars[-1].dt,
            price_trigger=bars[-1].close, price_invalidate=9.5, uid="B3-x", strength=0.6,
        )
        metrics = build_metrics(result, bars)
        scored = score_candidate_v2(result, signal, metrics)
        self.assertTrue(any("回抽重新进入中枢" in r for r in scored["hard_filter"]["reasons"]))


class TestT4Bias(unittest.TestCase):
    """T4 不得仅凭“检测已保证的条件”拿高分（回归 P1-2）。"""

    def _metrics(self, step, volume_tail=None):
        closes = [10 * (1 + step) ** i for i in range(140)]
        volumes = [1_000_000.0] * 140
        if volume_tail:
            for i, value in enumerate(volume_tail):
                volumes[-len(volume_tail) + i] = value
        bars = make_bars(closes, volumes=volumes)
        result = fake_result(bars, kind="上涨")
        return build_metrics(result, bars), bars

    def _score(self, metrics, bars):
        candidate = SimpleNamespace(
            type="T4", direction=1, dt=bars[-1].dt, dt_confirm=bars[-1].dt,
            price_trigger=bars[-1].close,
            price_invalidate=bars[-1].close * 0.97,
            uid="T4-x", strength=0.5, evidence={},
        )
        return score_candidate_v2(SimpleNamespace(signals=[]), candidate, metrics)

    def test_mild_trend_does_not_get_free_points(self):
        metrics, bars = self._metrics(0.0005)
        scored = self._score(metrics, bars)
        self.assertLess(scored["parts"]["trend"]["score"], 15)
        self.assertLess(scored["parts"]["breakout"]["score"], 10)
        self.assertLess(scored["score"], 60)

    def test_strong_trend_scores_higher_but_not_saturated(self):
        # 回调缩量 + 突破放量 + 更快斜率
        tail = [700_000] * 5 + [1_800_000] * 3
        metrics, bars = self._metrics(0.004, volume_tail=tail)
        scored = self._score(metrics, bars)
        mild, mild_bars = self._metrics(0.0005)
        mild_scored = self._score(mild, mild_bars)
        self.assertGreater(scored["score"], mild_scored["score"])
        self.assertLess(scored["score"], 95)


class TestTrendContinuation(unittest.TestCase):
    def test_detects_uptrend_pullback_breakout(self):
        closes = [10 + i * 0.05 for i in range(90)]
        # 近 10 日回调后再创新高（收盘明确高于前 5 日高点）
        closes = closes[:80] + [closes[79] - 0.10, closes[79] - 0.15, closes[79] - 0.10,
                                closes[79] - 0.05, closes[79], closes[79] + 0.10,
                                closes[79] + 0.20, closes[79] + 0.30, closes[79] + 0.40,
                                closes[79] + 0.60]
        bars = make_bars(closes, volumes=[1_000_000] * 80 + [600_000] * 5 + [1_200_000] * 5)
        candidate = detect_trend_continuation(fake_result(bars, kind="上涨"), bars)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["kind"], "T4")

    def test_rejects_downtrend(self):
        bars = make_bars([20 - i * 0.05 for i in range(100)])
        self.assertIsNone(detect_trend_continuation(fake_result(bars), bars))


if __name__ == "__main__":
    unittest.main()
