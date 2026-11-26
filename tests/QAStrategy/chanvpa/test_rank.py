"""沪市 B2 榜单：纯排序/聚合逻辑测试（不连库）。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chanvpa.rank import (
    ChanVpaRanker,
    RankRequest,
    build_universe,
    collect_records,
    rank_rows,
    recent_b2_codes,
)


def bars(count: int = 12):
    start = datetime(2024, 1, 1)
    return [
        SimpleNamespace(dt=start + timedelta(days=index), close=10.0 + index)
        for index in range(count)
    ]


def signal(confirm_index: int, sig_type: str = "B2"):
    series = bars()
    return SimpleNamespace(
        type=sig_type,
        direction=1,
        dt_confirm=series[confirm_index].dt,
        evidence={},
    )


class UniverseTests(unittest.TestCase):
    def test_filters_non_sh_st_and_non_a_share(self):
        rows = [
            {"market": "SH", "code": "600000", "name": "浦发银行"},
            {"market": "SH", "code": "600001", "name": "ST 测试"},
            {"market": "SH", "code": "900901", "name": "B 股"},
            {"market": "SZ", "code": "000001", "name": "平安银行"},
            {"market": "SH", "code": "600000", "name": "重复"},
            {"market": "SH", "code": "688001", "name": "科创"},
        ]
        universe = build_universe(rows)
        self.assertEqual([item["security_id"] for item in universe], ["SH:600000", "SH:688001"])

    def test_keeps_st_when_requested(self):
        universe = build_universe(
            [{"market": "SH", "code": "600001", "name": "ST 测试"}], exclude_st=False)
        self.assertEqual(len(universe), 1)


class RecentSignalTests(unittest.TestCase):
    def test_window_filters_old_signal(self):
        result = SimpleNamespace(bars_raw=bars(), signals=[signal(5)])
        self.assertEqual(recent_b2_codes({"SH:600000": result}, window=5), {})
        self.assertIn("SH:600000", recent_b2_codes({"SH:600000": result}, window=6))

    def test_ignores_invalidated_and_expired(self):
        series = bars()
        dead = SimpleNamespace(type="B2", direction=1, dt_confirm=series[10].dt,
                               evidence={}, status="invalidated")
        stale = SimpleNamespace(type="B2", direction=1, dt_confirm=series[9].dt,
                                evidence={}, status="expired")
        result = SimpleNamespace(bars_raw=series, signals=[dead, stale])
        self.assertEqual(recent_b2_codes({"SH:600000": result}, window=30), {})

    def test_ignores_non_b2_and_unconfirmed(self):
        unconfirmed = SimpleNamespace(type="B2", direction=1, dt_confirm=None, evidence={})
        sell = signal(10, sig_type="S2")
        result = SimpleNamespace(bars_raw=bars(), signals=[unconfirmed, sell])
        self.assertEqual(recent_b2_codes({"SH:600000": result}, window=30), {})


class RecordTests(unittest.TestCase):
    def test_forward_return_only_when_horizon_completed(self):
        result = SimpleNamespace(bars_raw=bars(12), signals=[signal(5), signal(10)])
        records = collect_records(result, 3, security_id="SH:600000")
        self.assertEqual(len(records), 1)  # 5+3=8 在范围内；10+3=13 超出
        self.assertAlmostEqual(records[0]["return"], (18.0 / 15.0) - 1)

    def test_no_completed_horizon(self):
        result = SimpleNamespace(bars_raw=bars(12), signals=[signal(10)])
        self.assertEqual(collect_records(result, 5, security_id="SH:600000"), [])


class RankingTests(unittest.TestCase):
    def test_sorted_by_probability_then_score(self):
        rows = [
            {"security_id": "SH:1", "up_probability": 0.4, "score": 90, "confirmed_on": "2026-11-01"},
            {"security_id": "SH:2", "up_probability": 0.6, "score": 60, "confirmed_on": "2026-11-02"},
            {"security_id": "SH:3", "up_probability": 0.6, "score": 70, "confirmed_on": "2026-11-03"},
            {"security_id": "SH:4", "up_probability": None, "score": 99, "confirmed_on": "2026-11-04"},
        ]
        ranked = rank_rows(rows, limit=3)
        self.assertEqual([row["security_id"] for row in ranked], ["SH:3", "SH:2", "SH:1"])
        self.assertEqual([row["rank"] for row in ranked], [1, 2, 3])

    def test_limit(self):
        rows = [{"security_id": f"SH:{index}", "up_probability": 0.5} for index in range(5)]
        self.assertEqual(len(rank_rows(rows, limit=2)), 2)

    def test_composite_ranking_prefers_score(self):
        rows = [
            {"security_id": "SH:1", "composite": 60.0, "up_probability": 0.8, "score": 90},
            {"security_id": "SH:2", "composite": 75.0, "up_probability": 0.5, "score": 70},
            {"security_id": "SH:3", "composite": None, "up_probability": 0.9, "score": 95},
        ]
        ranked = rank_rows(rows, limit=3, ranking="composite")
        self.assertEqual([row["security_id"] for row in ranked], ["SH:2", "SH:1", "SH:3"])
        ranked_probability = rank_rows(rows, limit=3, ranking="b2_probability")
        self.assertEqual(ranked_probability[0]["security_id"], "SH:3")


class RequestTests(unittest.TestCase):
    def test_defaults(self):
        request = RankRequest().validate()
        self.assertEqual((request.horizon, request.window, request.limit), (5, 10, 100))

    def test_cache_key_ignores_limit(self):
        self.assertEqual(
            RankRequest(limit=10).cache_key(), RankRequest(limit=200).cache_key())

    def test_limit_only_truncates_payload(self):
        payload = {"status": "available", "rows": [1, 2, 3], "request": {"limit": 3}}
        limited = ChanVpaRanker._with_limit(payload, 2)
        self.assertEqual(limited["rows"], [1, 2])
        self.assertEqual(limited["request"]["limit"], 2)
        self.assertEqual(payload["rows"], [1, 2, 3])

    def test_rejects_invalid_values(self):
        for payload in (
            {"scope": "sz"},
            {"horizon": 2},
            {"window": 0},
            {"lookback_days": 100},
            {"limit": 201},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                RankRequest(**payload).validate()


if __name__ == "__main__":
    unittest.main()
