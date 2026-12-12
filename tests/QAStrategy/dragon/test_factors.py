"""Pure factor tests for the dragon strategy."""
import unittest
from datetime import date, timedelta

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAIndicator.dragon.leaders import analyze_board, score_candidates
from QUANTAXIS.QAIndicator.dragon.limits import (is_limit_down, is_limit_up,
                                                limit_prices, limit_ratio)
from QUANTAXIS.QAIndicator.dragon.regime import compute_regime
from QUANTAXIS.QAIndicator.dragon.series import percentile_rank
from QUANTAXIS.QAIndicator.dragon.tops import top_signals
from QUANTAXIS.QAIndicator.dragon.waves import second_wave


def bars_from(closes, *, start=date(2026, 1, 1), amount=100_000_000.0):
    result = []
    for index, close in enumerate(closes):
        result.append(Bar(
            date=(start + timedelta(days=index)).isoformat(),
            open=close * 0.995, high=close * 1.02, low=close * 0.98,
            close=close, vol=1000.0, amount=amount))
    return result


class LimitRuleTests(unittest.TestCase):
    def test_board_ratios(self):
        self.assertEqual(limit_ratio("SH:600000"), 0.10)
        self.assertEqual(limit_ratio("SZ:000001"), 0.10)
        self.assertEqual(limit_ratio("SZ:300750"), 0.20)
        self.assertEqual(limit_ratio("SH:688001"), 0.20)
        self.assertEqual(limit_ratio("BJ:830799"), 0.30)
        self.assertEqual(limit_ratio("SH:600000", "*ST某某"), 0.05)

    def test_limit_prices_round_half_up(self):
        self.assertEqual(limit_prices(10.0, 0.10), (11.0, 9.0))
        self.assertEqual(limit_prices(10.005, 0.10), (11.01, 9.0))

    def test_limit_flags(self):
        previous = Bar("2026-01-01", 10, 10.2, 9.8, 10, 1, 1)
        up = Bar("2026-01-02", 11, 11, 11, 11, 1, 1)
        down = Bar("2026-01-02", 9, 9, 9, 9, 1, 1)
        self.assertTrue(is_limit_up(up, previous.close, 0.10))
        self.assertTrue(is_limit_down(down, previous.close, 0.10))


class TopSignalTests(unittest.TestCase):
    def test_consecutive_big_down_is_hard_signal(self):
        closes = [10.0] * 30 + [9.2, 8.4]
        result = top_signals(bars_from(closes))
        self.assertTrue(result["signals"]["T1_consecutive_big_down"])
        self.assertIn("T1_T2_unrecovered", result["hard_signals"])

    def test_long_upper_shadow_at_high(self):
        closes = [10 + index * 0.2 for index in range(40)]
        bars = bars_from(closes)
        last = bars[-1]
        bars[-1] = Bar(last.date, last.open, last.close * 1.20, last.low,
                       last.close, last.vol, last.amount)
        result = top_signals(bars)
        self.assertTrue(result["signals"]["T3_long_shadow_small_body"]
                        or result["signals"]["T4_extreme_shadow"])

    def test_unavailable_when_too_few_bars(self):
        result = top_signals(bars_from([10.0, 10.1]))
        self.assertEqual(result["status"], "unavailable")


class SecondWaveTests(unittest.TestCase):
    def test_breakout_after_washout(self):
        closes = [10.0] * 5 + [10.0 + index for index in range(1, 11)]
        closes += [18.0, 16.0, 15.0, 15.5, 16.5, 21.0]
        bars = bars_from(closes)
        bars[-1] = Bar(bars[-1].date, bars[-1].open, bars[-1].high, bars[-1].low,
                       bars[-1].close, bars[-1].vol, 200_000_000.0)
        result = second_wave(bars, "SH:600000")
        self.assertEqual(result["status"], "available")
        self.assertGreater(result["A"]["gain"], 0.5)
        self.assertTrue(result["conditions"]["volume_ok"])
        self.assertTrue(result["factors"]["S7_breakout"])
        self.assertEqual(result["state"], "breakout")

    def test_washing_state(self):
        closes = [10.0] * 5 + [10.0 + index for index in range(1, 11)]
        # 洗盘低点 14.6 → 回撤 (20-14.6)/10=0.54，落在 v2 的 0.5–0.618 区间；
        # 收盘 15.5 回到下轨 (A 低 + 一半幅度 = 15.0) 之上，避免被判为长下影潜伏
        closes += [18.0, 17.0, 16.5, 14.6, 15.5]
        result = second_wave(bars_from(closes), "SH:600000")
        self.assertTrue(result["eligible"])
        self.assertEqual(result["state"], "washing")

    def test_v2_retrace_zone_is_half_to_golden(self):
        closes = [10.0] * 5 + [10.0 + index for index in range(1, 11)]
        closes += [18.0, 17.0, 16.5, 16.0, 15.8]  # 回撤 0.42：v1 区间内、v2 区间外
        result = second_wave(bars_from(closes), "SH:600000")
        self.assertFalse(result["conditions"]["retrace_in_zone"])
        self.assertNotEqual(result["state"], "washing")

    def test_weak_a_wave_is_not_breakout(self):
        closes = [10.0] * 20 + [10.2, 10.4, 10.6, 10.8, 11.0,
                                10.8, 10.6, 10.5, 10.7, 11.5]
        result = second_wave(bars_from(closes), "SH:600000")
        self.assertFalse(result["eligible"])
        self.assertFalse(result["conditions"]["gain_ok"])
        self.assertNotEqual(result["state"], "breakout")

    def test_strong_a_wave_outside_retrace_zone_is_not_breakout(self):
        closes = [10.0] * 10 + [10.0 + index for index in range(1, 11)] + [19.0, 19.5, 21.0]
        result = second_wave(bars_from(closes), "SH:600000")
        self.assertFalse(result["eligible"])
        self.assertFalse(result["conditions"]["retrace_in_zone"])
        self.assertNotEqual(result["state"], "breakout")


class LeaderScoreTests(unittest.TestCase):
    def test_limit_up_board_top_gets_leader_stage(self):
        member_a = bars_from([10.0] * 20 + [11.0])
        member_b = bars_from([10.0] * 20 + [10.2])
        analysis = analyze_board(
            "b1", "测试板块", ["SH:600000", "SH:600001"],
            {"SH:600000": member_a, "SH:600001": member_b},
            names={"SH:600000": "甲", "SH:600001": "乙"},
            as_of=member_a[-1].date, lookback=20)
        ranked = score_candidates(analysis)
        self.assertEqual(ranked[0]["security_id"], "SH:600000")
        self.assertEqual(ranked[0]["stage"], "leader")
        self.assertGreater(ranked[0]["evidence"]["D1_limit_up"], 0)
        self.assertGreater(ranked[0]["evidence"]["D3_board_top1"], 0)


class ShortHistoryAndRegimeTests(unittest.TestCase):
    def test_t8_works_for_short_history(self):
        closes = [10.0 * (1.05 ** index) for index in range(40)]
        result = top_signals(bars_from(closes))
        self.assertEqual(result["signals"]["T8_runup_exhaustion"], 1.0)
        self.assertEqual(result["unavailable"], [])

    def test_t8_is_explicit_when_history_too_short(self):
        closes = [10.0 * (1.2 ** index) for index in range(10)]
        result = top_signals(bars_from(closes))
        self.assertEqual(result["signals"]["T8_runup_exhaustion"], 0.0)
        self.assertTrue(any("T8" in item for item in result["unavailable"]))

    def test_regime_m8_m9_are_wired_and_m10_removed(self):
        rows = [{"ret": 0.01, "limit_up": True, "limit_down": False,
                 "amount": 100_000_000.0, "consec_limit": 2} for _ in range(10)]
        result = compute_regime(
            rows, amount_history=[100_000_000.0] * 250,
            index_close=3000, index_ma20=2900, index_ma60=2800)
        self.assertIsNotNone(result["factors"]["M8"])
        self.assertTrue(result["factors"]["M9"])
        self.assertNotIn("M10", result["factors"])
        empty = compute_regime(rows)
        self.assertIsNone(empty["factors"]["M8"])
        self.assertIsNone(empty["factors"]["M9"])


class ScoreEvidenceTests(unittest.TestCase):
    def test_d7_d11_d12_are_scored(self):
        member_a = bars_from([10.0] * 20 + [11.0])
        member_b = bars_from([10.0] * 20 + [10.2])
        analysis = analyze_board(
            "b1", "测试板块", ["SH:600000", "SH:600001"],
            {"SH:600000": member_a, "SH:600001": member_b},
            names={"SH:600000": "甲", "SH:600001": "乙"},
            as_of=member_a[-1].date, lookback=20,
            first_dates={"SH:600000": "2026-01-01", "SH:600001": "2026-01-01"})
        evidence = score_candidates(analysis)[0]["evidence"]
        for key in ("D7_leadership_persistence", "D11_new_listing", "D12_board_size"):
            self.assertIn(key, evidence)
        self.assertEqual(evidence["D11_basis"], "listed_days")

    def test_ex_rights_day_skips_limit_and_return(self):
        bars = bars_from([10.0, 10.0, 11.0])
        security_id = "SH:600000"
        analysis = analyze_board(
            "b1", "测试板块", [security_id], {security_id: bars},
            names={security_id: "甲"}, as_of=bars[-1].date,
            ex_rights={(security_id, bars[-1].date)})
        item = analysis["metrics"][security_id]
        self.assertIsNone(item["ret"])
        self.assertFalse(item["limit_up"])

    def test_breakout_requires_volume(self):
        closes = [10.0] * 5 + [10.0 + index for index in range(1, 11)]
        closes += [18.0, 16.0, 15.0, 15.5, 16.5, 21.0]
        result = second_wave(bars_from(closes), "SH:600000")
        self.assertTrue(result["factors"]["S7_price_breakout"])
        self.assertFalse(result["factors"]["S7_volume_ok"])
        self.assertFalse(result["factors"]["S7_breakout"])
        self.assertNotEqual(result["state"], "breakout")

    def test_percentile_rank_none_is_safe(self):
        self.assertIsNone(percentile_rank(None, [0.1, 0.2]))


if __name__ == "__main__":
    unittest.main()
