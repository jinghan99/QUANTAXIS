"""D1：模拟盘日频下单计划测试（纯计算）。"""
from __future__ import annotations

import unittest
from datetime import date, datetime

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.paper import (
    HoldingState,
    PaperAccount,
    apply_order_to_state,
    plan_orders,
)
from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

AS_OF = date(2024, 5, 10)


class Sig:
    def __init__(self, sig_type, uid="", invalidate=0.0, confirmed=AS_OF):
        self.type = sig_type
        self.uid = uid or f"{sig_type}-1"
        self.price_invalidate = invalidate
        self.dt_confirm = datetime.combine(confirmed, datetime.min.time())


class Res:
    def __init__(self, symbol, signals=()):
        self.symbol = symbol
        self.signals = list(signals)


def holding(symbol="SZ000001", **kwargs) -> HoldingState:
    defaults = dict(
        symbol=symbol,
        shares=1000,
        cost=10_000.0,
        buy_date=date(2024, 5, 1),
        peak=10.0,
        entry_signal="B3",
        entry_uid="B3-old",
    )
    defaults.update(kwargs)
    return HoldingState(**defaults)


class TestPlanOrders(unittest.TestCase):
    def test_buy_signal_creates_order(self):
        plans = plan_orders(
            [Res("SZ000001", [Sig("B3", uid="B3-new")])],
            PaperAccount(cash=100_000),
            {"SZ000001": 10.0},
            AS_OF,
        )
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["side"], "buy")
        self.assertEqual(plans[0]["reason"], "B3")
        self.assertEqual(plans[0]["uid"], "B3-new")

    def test_sell_signal_creates_order(self):
        account = PaperAccount(cash=0.0, holdings={"SZ000001": holding()})
        plans = plan_orders(
            [Res("SZ000001", [Sig("S1")])], account, {"SZ000001": 10.5}, AS_OF
        )
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["reason"], "signal_S1")
        self.assertEqual(plans[0]["fraction"], 1.0)

    def test_trailing_stop_creates_order(self):
        account = PaperAccount(cash=0.0, holdings={"SZ000001": holding(peak=13.0)})
        plans = plan_orders([Res("SZ000001")], account, {"SZ000001": 11.8}, AS_OF)
        self.assertEqual([p["reason"] for p in plans], ["trailing_stop"])

    def test_t_plus_one_blocks_same_day_sell(self):
        account = PaperAccount(
            cash=0.0,
            holdings={"SZ000001": holding(peak=13.0, buy_date=AS_OF)},
        )
        plans = plan_orders(
            [Res("SZ000001", [Sig("S1")])], account, {"SZ000001": 11.8}, AS_OF
        )
        self.assertEqual(plans, [])

    def test_max_positions_blocks_buy(self):
        account = PaperAccount(cash=100_000, holdings={"SZ000002": holding("SZ000002")})
        plans = plan_orders(
            [Res("SZ000001", [Sig("B3")])],
            account,
            {"SZ000001": 10.0},
            AS_OF,
            PortfolioConfig(max_positions=1),
        )
        self.assertEqual(plans, [])

    def test_reduce_switch_uses_fraction(self):
        account = PaperAccount(
            cash=0.0,
            holdings={
                "SZ000001": holding(entry_zs_zg=12.0, entry_zs_zd=11.0, peak=12.5)
            },
        )
        plans = plan_orders(
            [Res("SZ000001")],
            account,
            {"SZ000001": 11.5},
            AS_OF,
            PortfolioConfig(reduce_on_zs_retrace=True, reduce_fraction=0.5),
        )
        self.assertEqual(plans[0]["reason"], "zs_retrace_reduce")
        self.assertAlmostEqual(plans[0]["fraction"], 0.5)

    def test_reduce_only_once(self):
        account = PaperAccount(
            cash=0.0,
            holdings={
                "SZ000001": holding(
                    entry_zs_zg=12.0, entry_zs_zd=11.0, peak=12.5, reduced=True
                )
            },
        )
        plans = plan_orders(
            [Res("SZ000001")],
            account,
            {"SZ000001": 11.5},
            AS_OF,
            PortfolioConfig(reduce_on_zs_retrace=True),
        )
        self.assertEqual(plans, [])


class TestApplyOrder(unittest.TestCase):
    def test_buy_creates_holding(self):
        account = PaperAccount(cash=100_000)
        apply_order_to_state(
            account, {"symbol": "SZ000001", "side": "buy", "signal_type": "B3"},
            shares=1000, price=10.0, fee=5.0,
        )
        self.assertEqual(account.holdings["SZ000001"].shares, 1000)
        self.assertAlmostEqual(account.cash, 100_000 - 10_000 - 5.0)

    def test_partial_sell_marks_reduced(self):
        account = PaperAccount(cash=0.0, holdings={"SZ000001": holding()})
        apply_order_to_state(
            account,
            {"symbol": "SZ000001", "side": "sell", "reason": "zs_retrace_reduce"},
            shares=500, price=11.0, fee=3.0,
        )
        self.assertTrue(account.holdings["SZ000001"].reduced)
        self.assertEqual(account.holdings["SZ000001"].shares, 500)

    def test_full_sell_removes_holding(self):
        account = PaperAccount(cash=0.0, holdings={"SZ000001": holding(shares=500)})
        apply_order_to_state(
            account,
            {"symbol": "SZ000001", "side": "sell", "reason": "signal_S1"},
            shares=500, price=11.0, fee=3.0,
        )
        self.assertNotIn("SZ000001", account.holdings)


def _bars(symbol, closes):
    from datetime import timedelta

    from QUANTAXIS.QAIndicator.chan import RawBar

    out = []
    for i, close in enumerate(closes):
        out.append(
            RawBar(
                symbol=symbol,
                dt=datetime(2024, 5, 1) + timedelta(days=i),
                open=close,
                high=close,
                low=close,
                close=close,
                vol=1000.0,
                amount=1e9,
                freq="D",
                idx=i,
            )
        )
    return out


def _result(symbol, closes, signals):
    class R:
        pass

    r = R()
    r.symbol = symbol
    r.bars_raw = _bars(symbol, closes)
    r.zs_list = []
    r.signals = signals
    return r


class SigFull:
    def __init__(self, sig_type, uid, dt):
        self.type = sig_type
        self.uid = uid
        self.direction = 1 if sig_type.startswith("B") else -1
        self.evidence = {}
        self.price_invalidate = 0.0
        self.dt = dt
        self.dt_confirm = dt


class TestSimulateReconciliation(unittest.TestCase):
    """dry-run 撮合必须与 ``run_portfolio`` 逐笔一致。"""

    def _run(self):
        a = _result(
            "SZ000001",
            [10, 10, 11, 12, 10.5, 10],
            [
                SigFull("B3", "b3-a", datetime(2024, 5, 1)),
                SigFull("S1", "s1-a", datetime(2024, 5, 4)),
            ],
        )
        b = _result(
            "SZ000002",
            [20, 20.2, 21, 20.5, 21.5, 21],
            [SigFull("B1", "b1-b", datetime(2024, 5, 1))],
        )
        return [a, b]

    def test_trades_match_run_portfolio(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio

        results = self._run()
        cfg = PortfolioConfig(
            initial_cash=200_000, max_positions=2, trail_pct=0.5, sell_types=("S1",)
        )
        reference = run_portfolio({r.symbol: r for r in results}, cfg)
        dry = simulate(results, cfg)
        ref = [
            (t.dt, t.side, t.shares, round(t.price, 6), t.reason)
            for t in reference.trades
        ]
        got = [
            (t.dt, t.side, t.shares, round(t.price, 6), t.reason)
            for t in dry["trades"]
        ]
        self.assertEqual(ref, got)
        self.assertEqual(reference.equity[-1], dry["equity"][-1])

    def test_empty_window_raises(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate

        with self.assertRaises(ValueError):
            simulate(self._run(), PortfolioConfig(), start=date(2030, 1, 1))


class TestIdempotency(unittest.TestCase):
    """D2：同输入同日重跑必须逐字节一致。"""

    def _results(self):
        return TestSimulateReconciliation()._run()

    def test_same_inputs_same_run_id_and_digest(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        results = self._results()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        first = simulate(results, cfg, start=date(2024, 5, 1))
        second = simulate(results, cfg, start=date(2024, 5, 1))
        self.assertEqual(first["run_id"], second["run_id"])
        self.assertEqual(first["digest"], second["digest"])
        self.assertEqual(
            [t.to_dict() for t in first["trades"]],
            [t.to_dict() for t in second["trades"]],
        )
        self.assertTrue(first["run_id"].startswith("PAPER-"))

    def test_config_change_changes_run_id(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        results = self._results()
        a = simulate(results, PortfolioConfig(trail_pct=0.5), start=date(2024, 5, 1))
        b = simulate(results, PortfolioConfig(trail_pct=0.2), start=date(2024, 5, 1))
        self.assertNotEqual(a["run_id"], b["run_id"])
        self.assertNotEqual(a["config_fingerprint"], b["config_fingerprint"])

    def test_window_change_changes_digest_but_keeps_run_id(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        results = self._results()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        a = simulate(results, cfg, start=date(2024, 5, 1))
        b = simulate(results, cfg, start=date(2024, 5, 3))
        self.assertEqual(a["run_id"], b["run_id"])
        self.assertNotEqual(a["digest"], b["digest"])

    def test_explicit_run_id_is_preserved(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        out = simulate(
            self._results(),
            PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5),
            start=date(2024, 5, 1),
            run_id="PAPER-CUSTOM",
        )
        self.assertEqual(out["run_id"], "PAPER-CUSTOM")


class TestPaperJobs(unittest.TestCase):
    """D3：收盘生成委托 → 开盘确认成交（本地台账）。"""

    def _results(self):
        return TestSimulateReconciliation()._run()

    def test_close_then_confirm_matches(self):
        import tempfile

        from QUANTAXIS.QAStrategy.chan.paper_job import close_job, confirm_job
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        close_day = date(2024, 5, 1)
        with tempfile.TemporaryDirectory() as tmp:
            orders = close_job(self._results(), cfg, close_day, tmp)
            self.assertTrue(orders["orders"])
            confirm = confirm_job(
                self._results(), cfg, date(2024, 5, 2), close_day, tmp
            )
            self.assertTrue(confirm["orders_found"])
            self.assertEqual(confirm["status"], "pass", msg=confirm)
            self.assertEqual(confirm["missing"], [])
            self.assertGreaterEqual(len(confirm["matched"]), 1)

    def test_missing_orders_is_explicit(self):
        import tempfile

        from QUANTAXIS.QAStrategy.chan.paper_job import confirm_job
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        with tempfile.TemporaryDirectory() as tmp:
            confirm = confirm_job(
                self._results(), cfg, date(2024, 5, 2), date(2024, 4, 30), tmp
            )
            self.assertFalse(confirm["orders_found"])
            self.assertIn(confirm["status"], ("pass", "fail"))


class TestCloseCallback(unittest.TestCase):
    """D5：收盘快照里的委托必须与次日成交/拒单对应。"""

    def test_on_close_exposes_next_day_orders(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate
        from QUANTAXIS.QAStrategy.chan.portfolio import PortfolioConfig

        results = TestSimulateReconciliation()._run()
        cfg = PortfolioConfig(initial_cash=200_000, max_positions=2, trail_pct=0.5)
        seen = {}
        out = simulate(results, cfg, start=date(2024, 5, 1), on_close=lambda d, s: seen.update({d: s}))
        self.assertTrue(seen)
        first_day = min(seen)
        planned = {(o["symbol"], o["side"]) for o in seen[first_day]["orders"]}
        next_day = min(d for d in out["dates"] if d > first_day)
        executed = {(t.symbol, t.side) for t in out["trades"] if t.dt.date() == next_day}
        rejected = {
            (r["symbol"], r["side"])
            for r in out["rejections"]
            if r["dt"] == next_day.isoformat()
        }
        self.assertTrue(planned)
        self.assertTrue(planned <= (executed | rejected), msg=(planned, executed, rejected))
        self.assertTrue(executed <= planned)


if __name__ == "__main__":
    unittest.main()
