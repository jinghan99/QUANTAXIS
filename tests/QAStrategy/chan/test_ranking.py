"""信号榜排序规则测试（纯计算，不连库）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAIndicator.chan.engine import ChanResult
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAIndicator.chan.signals import Signal
from QUANTAXIS.QAStrategy.chan.ranking import rank_signals, recent_signals


def bars(n, start=datetime(2024, 1, 1), code="SH600000"):
    return [
        RawBar(code, start + timedelta(days=i), 10, 10.2, 9.8, 10, 1e5, 1e6, "D", i)
        for i in range(n)
    ]


def sig(uid, kind, dt, strength=0.5, confirm=True, status="confirmed"):
    return Signal(
        uid=uid,
        type=kind,
        direction=1 if kind.startswith("B") else -1,
        freq="D",
        dt=dt,
        price_trigger=10.0,
        price_invalidate=9.0,
        strength=strength,
        grade="normal",
        dt_confirm=dt + timedelta(days=1) if confirm else None,
        status=status,
    )


def result(code, bars_list, signals):
    return ChanResult(
        symbol=code,
        freq="D",
        params=ChanParams(),
        params_hash="x",
        bars_raw=bars_list,
        bars=[],
        fxs=[],
        bis=[],
        xds=[],
        zs_list=[],
        trends=[],
        signals=signals,
        hist=[],
    )


class TestRecentSignals(unittest.TestCase):
    def test_invalidated_and_expired_are_excluded(self):
        b = bars(30)
        res = result("SH600000", b, [
            sig("dead", "B1", b[27].dt, status="invalidated"),
            sig("old", "B2", b[26].dt, status="expired"),
            sig("live", "B3", b[25].dt),
        ])
        self.assertEqual([i["uid"] for i in recent_signals(res, window=10)], ["live"])

    def test_window_filters_old_signals(self):
        b = bars(30)
        res = result("SH600000", b, [sig("old", "B1", b[2].dt), sig("new", "B1", b[27].dt)])
        items = recent_signals(res, window=10)
        self.assertEqual([i["uid"] for i in items], ["new"])
    def test_unconfirmed_signal_excluded(self):
        b = bars(30)
        res = result("SH600000", b, [sig("pending", "B1", b[28].dt, confirm=False)])
        self.assertEqual(recent_signals(res, window=10), [])

    def test_sell_signals_excluded(self):
        b = bars(30)
        res = result("SH600000", b, [sig("s", "S1", b[28].dt)])
        self.assertEqual(recent_signals(res, window=10), [])


class TestRankSignals(unittest.TestCase):
    def _results(self):
        b = bars(30)
        return {
            "SH600000": result("SH600000", b, [sig("a", "B1", b[20].dt, strength=0.4)]),
            "SZ000001": result("SZ000001", b, [sig("b", "B3", b[26].dt, strength=0.8)]),
            "SZ000002": result("SZ000002", b, [sig("c", "B2", b[24].dt, strength=0.6)]),
            "SZ000003": result("SZ000003", b, []),
        }

    def test_sorted_by_most_recent_confirm(self):
        """最新确认的买点排最前，强度只做同日后备排序。"""
        rows = rank_signals(self._results(), window=10, limit=10)
        self.assertEqual([r["security_id"] for r in rows], ["SZ000001", "SZ000002", "SH600000"])
        stamps = [r["dt_confirm"] for r in rows]
        self.assertEqual(stamps, sorted(stamps, reverse=True))

    def test_recency_beats_strength(self):
        b = bars(30)
        results = {
            "SH600000": result("SH600000", b, [sig("strong-old", "B1", b[20].dt, strength=0.99)]),
            "SZ000001": result("SZ000001", b, [sig("weak-new", "B2", b[27].dt, strength=0.30)]),
        }
        rows = rank_signals(results, window=10, limit=10)
        self.assertEqual(rows[0]["security_id"], "SZ000001")

    def test_same_day_falls_back_to_strength(self):
        b = bars(30)
        results = {
            "SH600000": result("SH600000", b, [sig("a", "B1", b[26].dt, strength=0.4)]),
            "SZ000001": result("SZ000001", b, [sig("b", "B3", b[26].dt, strength=0.9)]),
        }
        rows = rank_signals(results, window=10, limit=10)
        self.assertEqual([r["security_id"] for r in rows], ["SZ000001", "SH600000"])

    def test_limit(self):
        rows = rank_signals(self._results(), window=10, limit=2)
        self.assertEqual(len(rows), 2)

    def test_no_signal_means_empty(self):
        self.assertEqual(rank_signals({"SZ000003": self._results()["SZ000003"]}, 10), [])

    def test_payload_fields(self):
        row = rank_signals(self._results(), window=10, limit=1)[0]
        for key in ("security_id", "signal_type", "dt_confirm", "strength", "last_close", "bars"):
            self.assertIn(key, row)
        self.assertEqual(row["signal_type"], "B3")

    def test_trend_stage_is_observed_but_off_by_default(self):
        """``trend_stage`` 只作观测：默认排序不变，开启后才在**同日**内生效。"""
        b = bars(30)
        early = sig("a", "B1", b[26].dt, strength=0.4)
        late = sig("b", "B1", b[26].dt, strength=0.9)
        early.evidence = {"obs": {"trend_stage": {"stage": "startup"}}}
        late.evidence = {"obs": {"trend_stage": {"stage": "divergence"}}}
        results = {
            "SH600000": result("SH600000", b, [early]),
            "SZ000001": result("SZ000001", b, [late]),
        }
        default = rank_signals(results, window=10, limit=10)
        self.assertEqual([r["security_id"] for r in default], ["SZ000001", "SH600000"])
        self.assertEqual(default[0]["trend_stage"], "divergence")

        staged = rank_signals(results, window=10, limit=10, prefer_stage=True)
        self.assertEqual([r["security_id"] for r in staged], ["SH600000", "SZ000001"])

    def test_trend_stage_does_not_beat_recency(self):
        """开启 ``prefer_stage`` 也不得越过确认日：新信号仍排在前。"""
        b = bars(30)
        old = sig("old", "B1", b[20].dt, strength=0.99)
        old.evidence = {"obs": {"trend_stage": {"stage": "startup"}}}
        new = sig("new", "B1", b[27].dt, strength=0.3)
        new.evidence = {"obs": {"trend_stage": {"stage": "unclear"}}}
        results = {
            "SH600000": result("SH600000", b, [old]),
            "SZ000001": result("SZ000001", b, [new]),
        }
        rows = rank_signals(results, window=10, limit=10, prefer_stage=True)
        self.assertEqual(rows[0]["security_id"], "SZ000001")
