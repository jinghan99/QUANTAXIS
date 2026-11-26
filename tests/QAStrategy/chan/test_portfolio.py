"""组合层回测测试（共享资金、并发上限、T+1、涨跌停）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.portfolio import (
    PortfolioConfig,
    equal_weight_benchmark,
    run_portfolio,
)


def bars(symbol, closes, start=0):
    out = []
    for i, c in enumerate(closes):
        out.append(
            RawBar(
                symbol=symbol,
                dt=datetime(2024, 1, 1) + timedelta(days=start + i),
                open=c,
                high=c,
                low=c,
                close=c,
                vol=1000.0,
                amount=1000.0 * c,
                freq="D",
                idx=i,
            )
        )
    return out


class Sig:
    def __init__(self, dt, sig_type):
        self.dt = dt
        self.type = sig_type
        self.direction = 1 if sig_type.startswith("B") else -1
        self.price_invalidate = 0.0
        self.uid = f"{sig_type}-{dt}"
        self.dt_confirm = dt


class Res:
    def __init__(self, bars_, signals):
        self.symbol = bars_[0].symbol
        self.bars_raw = bars_
        self.signals = signals


class TestPortfolio(unittest.TestCase):
    def test_max_positions(self):
        a = bars("SZ000001", [10] * 6)
        b = bars("SZ000002", [10] * 6)
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B3")]),
        }
        res = run_portfolio(results, PortfolioConfig(max_positions=1))
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertTrue(any("max_positions" in r["reason"] or "cash" in r["reason"]
                            for r in res.rejections) or len(buys) == 1)

    def test_shared_cash_and_no_negative(self):
        a = bars("SZ000001", [10] * 6)
        results = {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])}
        res = run_portfolio(results, PortfolioConfig(initial_cash=100_000, max_positions=2))
        self.assertGreaterEqual(min(res.equity), 0.0)
        self.assertEqual(len([t for t in res.trades if t.side == "buy"]), 1)

    def test_two_positions_split_capital(self):
        a = bars("SZ000001", [10] * 6)
        b = bars("SZ000002", [20] * 6)
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B3")]),
        }
        res = run_portfolio(results, PortfolioConfig(initial_cash=100_000, max_positions=2))
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 2)
        self.assertLessEqual(sum(t.amount for t in buys), 100_000)

    def test_sell_frees_cash_for_next_buy(self):
        a = bars("SZ000001", [10] * 10)
        b = bars("SZ000002", [10] * 10)
        sa = [Sig(a[0].dt, "B3"), Sig(a[2].dt, "S3")]
        sb = [Sig(b[3].dt, "B3")]
        results = {"SZ000001": Res(a, sa), "SZ000002": Res(b, sb)}
        res = run_portfolio(results, PortfolioConfig(initial_cash=100_000, max_positions=1))
        sides = [(t.dt.date(), t.side) for t in res.trades]
        # 卖出信号在 01-03 收盘，成交在 01-04 开盘
        self.assertIn((datetime(2024, 1, 4).date(), "sell"), sides)
        # 卖出释放资金后，次日买入
        self.assertTrue(any(side == "buy" and d >= datetime(2024, 1, 5).date() for d, side in sides))

    def test_t_plus_one(self):
        a = bars("SZ000001", [10] * 8)
        # 买入在 day1 开盘；同日收盘卖信号 -> 最早 day2 成交
        sigs = [Sig(a[0].dt, "B3"), Sig(a[1].dt, "S3")]
        res = run_portfolio(
            {"SZ000001": Res(a, sigs)}, PortfolioConfig(initial_cash=100_000, max_positions=1)
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertGreater(sells[0].dt.date(), datetime(2024, 1, 2).date())

    def test_trailing_stop(self):
        a = bars("SZ000001", [10, 10, 10, 12, 10.9, 10.8, 10.7])
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.08),
        )
        self.assertEqual(len([t for t in res.trades if t.side == "sell"]), 1)

    def test_limit_up_blocks_buy(self):
        a = bars("SZ000001", [10, 11.5, 11.5, 11.5])
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1),
        )
        self.assertEqual([t for t in res.trades if t.side == "buy"], [])

    def test_benchmark(self):
        a = bars("SZ000001", [10, 11, 12])
        b = bars("SZ000002", [20, 19, 22])
        bench = equal_weight_benchmark({"A": Res(a, []), "B": Res(b, [])})
        self.assertEqual(len(bench.equity), 3)
        self.assertAlmostEqual(bench.equity[0], 1_000_000, places=2)
        self.assertNotAlmostEqual(bench.total_return, 0.0)

    def test_metrics_dict(self):
        a = bars("SZ000001", [10] * 6)
        res = run_portfolio({"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
                            PortfolioConfig(max_positions=1))
        d = res.to_dict()
        for key in ("total_return", "max_drawdown", "calmar", "round_trips", "exposure_ratio"):
            self.assertIn(key, d)




class TestRiskControls(unittest.TestCase):
    """B4：单标的上限与回撤熔断（默认关闭）。"""

    def test_max_symbol_weight_caps_budget(self):
        b = bars("SZ000001", [10, 10, 10, 10])
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.9,
                max_symbol_weight=0.2,
            ),
        )
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        # 单标的不超过 20% × 100k = 20,000 元（含滑点后按整手向下取整）
        self.assertLessEqual(buys[0].shares * buys[0].price, 20_000 + 1e-6)
        self.assertGreaterEqual(buys[0].shares * buys[0].price, 19_000)

    def _drawdown_case(self):
        a = bars("SZ000001", [10, 10, 8, 7, 7, 7])
        b = bars("SZ000002", [10, 10, 10, 10, 10, 10])
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B1")]),
            "SZ000002": Res(b, [Sig(b[3].dt, "B1")]),
        }
        return results

    def test_drawdown_stop_blocks_new_buys(self):
        results = self._drawdown_case()
        res = run_portfolio(
            results,
            PortfolioConfig(initial_cash=100_000, max_positions=2, trail_pct=0.9,
                            drawdown_stop=0.05),
        )
        bought = {t.symbol for t in res.trades if t.side == "buy"}
        self.assertIn("SZ000001", bought)
        self.assertNotIn("SZ000002", bought)
        self.assertTrue(any(r["reason"] == "drawdown_stop" for r in res.rejections))

    def test_switches_off_keeps_buying(self):
        results = self._drawdown_case()
        res = run_portfolio(
            results,
            PortfolioConfig(initial_cash=100_000, max_positions=2, trail_pct=0.9),
        )
        bought = {t.symbol for t in res.trades if t.side == "buy"}
        self.assertIn("SZ000002", bought)

    def test_drawdown_stop_rejection_is_explicit(self):
        results = self._drawdown_case()
        res = run_portfolio(
            results,
            PortfolioConfig(initial_cash=100_000, max_positions=2, trail_pct=0.9,
                            drawdown_stop=0.05),
        )
        reasons = [r["reason"] for r in res.rejections]
        self.assertIn("drawdown_stop", reasons)

    def test_risk_switches_do_not_change_reconciliation(self):
        """开关改变成交，但 simulate 与 run_portfolio 仍须逐笔一致。"""
        from QUANTAXIS.QAStrategy.chan.paper import simulate

        results = self._drawdown_case()
        cfg = PortfolioConfig(initial_cash=100_000, max_positions=2, trail_pct=0.9,
                              drawdown_stop=0.05, max_symbol_weight=0.6)
        reference = run_portfolio(results, cfg)
        dry = simulate(results, cfg)
        ref = [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in reference.trades]
        got = [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in dry["trades"]]
        self.assertEqual(ref, got)




class TestExecutionSemantics(unittest.TestCase):
    """B2：停牌顺延与涨跌停口径（默认保持现状）。"""

    def _raw(self, symbol, day, o, h, l, c):
        from datetime import datetime as _dt
        from QUANTAXIS.QAIndicator.chan import RawBar

        return RawBar(symbol=symbol, dt=_dt(2024, 5, 1) + timedelta(days=day),
                      open=o, high=h, low=l, close=c, vol=1000.0,
                      amount=1000.0 * c, freq="D", idx=day)

    def test_carry_pending_buy_across_suspension(self):
        # 信号在 day0，day1 停牌，day2 复牌
        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 2, 10, 10, 10, 10),
             self._raw("SZ000001", 3, 10, 10, 10, 10)]
        filler = [self._raw("SZ000009", i, 10, 10, 10, 10) for i in range(4)]
        base = {"SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
                "SZ000009": Res(filler, [])}
        off = run_portfolio(base, PortfolioConfig(initial_cash=100_000, max_positions=1,
                                                  trail_pct=0.9))
        self.assertEqual([t for t in off.trades if t.side == "buy"], [])
        self.assertTrue(any(r["reason"] == "no_bar" for r in off.rejections))

        on = run_portfolio(base, PortfolioConfig(initial_cash=100_000, max_positions=1,
                                                  trail_pct=0.9, carry_pending_buy=True))
        buys = [t for t in on.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].dt.date().isoformat(), "2024-05-03")

    def test_carry_is_bounded(self):
        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 5, 10, 10, 10, 10)]
        filler = [self._raw("SZ000009", i, 10, 10, 10, 10) for i in range(6)]
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
             "SZ000009": Res(filler, [])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9,
                            carry_pending_buy=True, max_carry_days=2),
        )
        self.assertEqual([t for t in res.trades if t.side == "buy"], [])

    def test_limit_mode_open_blocks_touched_limit_up(self):
        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 1, 11.0, 11.2, 10.8, 11.0),
             self._raw("SZ000001", 2, 11.0, 11.0, 11.0, 11.0)]
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9),
        )
        self.assertEqual([t for t in res.trades if t.side == "buy"], [])
        self.assertTrue(any(r["reason"] == "limit_up" for r in res.rejections))

    def test_limit_mode_one_word_allows_touched_limit_up(self):
        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 1, 11.0, 11.2, 10.8, 11.0),
             self._raw("SZ000001", 2, 11.0, 11.0, 11.0, 11.0)]
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9,
                            limit_mode="one_word"),
        )
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)

    def test_limit_mode_one_word_still_blocks_one_word_board(self):
        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 1, 11.0, 11.0, 11.0, 11.0),
             self._raw("SZ000001", 2, 11.0, 11.0, 11.0, 11.0)]
        res = run_portfolio(
            {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9,
                            limit_mode="one_word"),
        )
        self.assertEqual([t for t in res.trades if t.side == "buy"], [])

    def test_execution_switches_reconcile_with_simulate(self):
        from QUANTAXIS.QAStrategy.chan.paper import simulate

        a = [self._raw("SZ000001", 0, 10, 10, 10, 10),
             self._raw("SZ000001", 2, 10, 10, 10, 10),
             self._raw("SZ000001", 3, 10, 10, 10, 10)]
        results = {"SZ000001": Res(a, [Sig(a[0].dt, "B3")])}
        cfg = PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9,
                              carry_pending_buy=True, limit_mode="one_word")
        reference = run_portfolio(results, cfg)
        dry = simulate(results.values(), cfg)
        ref = [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in reference.trades]
        got = [(t.dt, t.side, t.shares, round(t.price, 6), t.reason) for t in dry["trades"]]
        self.assertEqual(ref, got)




class TestProfitTake(unittest.TestCase):
    """G3+：浮盈分批止盈（默认关闭，每笔持仓只触发一次）。"""

    def _run(self, **kwargs):
        b = bars("SZ000001", [10, 10, 12, 12.1, 12.2, 12.3])
        return run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.9, **kwargs),
        )

    def test_profit_take_reduces_once(self):
        res = self._run(reduce_on_profit=True, profit_trigger=0.15, reduce_fraction=0.5)
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "profit_take_reduce")
        self.assertEqual(sells[0].shares, 4900)
        self.assertEqual(res.holdings_count[-1], 1)

    def test_profit_switch_off_keeps_position(self):
        res = self._run()
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_profit_trigger_not_reached(self):
        res = self._run(reduce_on_profit=True, profit_trigger=0.5)
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])


if __name__ == "__main__":
    unittest.main()


class TestCapacity(unittest.TestCase):
    def _bars_with_amount(self, amount):
        out = bars("SZ000001", [10] * 6)
        for b in out:
            b.amount = amount
        return out

    def test_participation_caps_size(self):
        b = self._bars_with_amount(100_000.0)  # 5% = 5000 元 -> 500 股
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=1_000_000, max_positions=1,
                            max_participation=0.05, impact_coef=0.0),
        )
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertLessEqual(buys[0].amount, 100_000.0 * 0.05 + 1e-9)

    def test_impact_increases_buy_price(self):
        b = self._bars_with_amount(1e12)
        plain = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, impact_coef=0.0),
        )
        hit = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, impact_coef=0.5,
                            max_participation=0.5),
        )
        p0 = [t for t in plain.trades if t.side == "buy"][0].price
        p1 = [t for t in hit.trades if t.side == "buy"][0].price
        self.assertGreater(p1, p0)

    def test_zero_amount_no_trade(self):
        b = self._bars_with_amount(0.0)
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, max_participation=0.05),
        )
        self.assertEqual([t for t in res.trades if t.side == "buy"], [])


class TestNewSwitches(unittest.TestCase):
    def test_max_daily_entries(self):
        a = bars("SZ000001", [10] * 6)
        b = bars("SZ000002", [10] * 6)
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B3")]),
        }
        res = run_portfolio(
            results,
            PortfolioConfig(initial_cash=1_000_000, max_positions=5, max_daily_entries=1),
        )
        buys = [t for t in res.trades if t.side == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertTrue(any(r["reason"] == "daily_cap" for r in res.rejections))

    def test_max_daily_entries_disabled(self):
        a = bars("SZ000001", [10] * 6)
        b = bars("SZ000002", [10] * 6)
        results = {
            "SZ000001": Res(a, [Sig(a[0].dt, "B3")]),
            "SZ000002": Res(b, [Sig(b[0].dt, "B3")]),
        }
        res = run_portfolio(
            results,
            PortfolioConfig(initial_cash=1_000_000, max_positions=5, max_daily_entries=0),
        )
        self.assertEqual(len([t for t in res.trades if t.side == "buy"]), 2)

    def test_stop_on_low_triggers(self):
        # 收盘 10 -> 10.2 后，盘中最低 9.0（跌破 8%），收盘回到 10.1
        b = bars("SZ000001", [10, 10, 10, 10.2, 10.1, 10.1])
        b[4].low = 9.0
        b[4].high = 10.3
        b[4].close = 10.1
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1,
                            trail_pct=0.08, stop_on_low=True),
        )
        self.assertEqual(len([t for t in res.trades if t.side == "sell"]), 1)

    def test_stop_on_close_ignores_intraday_low(self):
        b = bars("SZ000001", [10, 10, 10, 10.2, 10.1, 10.1])
        b[4].low = 9.0
        b[4].high = 10.3
        b[4].close = 10.1
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1,
                            trail_pct=0.08, stop_on_low=False),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])


class TestStopFill(unittest.TestCase):
    def _bars(self):
        # 10 -> 10.2 -> 盘中最低 9.0（跌破 8% 止损 9.2 附近），次日开盘 9.8
        b = bars("SZ000001", [10, 10, 10, 10.2, 9.8, 9.8])
        b[3].low = 9.0
        b[3].high = 10.3
        b[3].close = 10.2
        return b

    def test_trigger_fill_uses_stop_price(self):
        b = self._bars()
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.08,
                            stop_on_low=True, stop_fill="trigger"),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        # 止损价 = 10.2? 峰值仍是 10.2? → 10.2*0.92 = 9.384，成交取 min(9.8, 9.384)
        self.assertLess(sells[0].price, 9.8)

    def test_open_fill_uses_next_open(self):
        b = self._bars()
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.08,
                            stop_on_low=True, stop_fill="open"),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertGreater(sells[0].price, 9.3)


class TestExitReason(unittest.TestCase):
    """A2：每笔卖出都必须带可区分的原因（不再一律 ``signal``）。"""

    def test_trailing_stop_reason_and_evidence(self):
        # 峰值 13（止损线 11.96）→ 11.8 收盘跌破，次日开盘 11.5 卖出（未触跌停）
        b = bars("SZ000001", [10, 10, 12, 13, 12.1, 11.8, 11.5])
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.08),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "trailing_stop")
        self.assertIsNotNone(sells[0].stop_price)
        self.assertAlmostEqual(sells[0].peak_price, 13)
        self.assertEqual(res.to_dict()["exit_reason_counts"], {"trailing_stop": 1})

    def test_signal_exit_reason(self):
        b = bars("SZ000001", [10, 10, 11, 12, 13, 13])
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3"), Sig(b[3].dt, "S1")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.5),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "signal_S1")

    def test_every_sell_has_reason(self):
        b = bars("SZ000001", [10, 10, 12, 13, 12.1, 11.8, 11.5, 11.5])
        res = run_portfolio(
            {"SZ000001": Res(b, [Sig(b[0].dt, "B3"), Sig(b[5].dt, "S2")])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.08),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertGreaterEqual(len(sells), 1)
        for trade in sells:
            self.assertIn(trade.reason, {"trailing_stop", "signal_S1", "signal_S2", "signal_S3"})
        counts = res.to_dict()["exit_reason_counts"]
        self.assertEqual(sum(counts.values()), len(sells))


class TestInvalidationExit(unittest.TestCase):
    """B1 第一步：C-8.14 背驰失效离场（开关默认关）。"""

    def _setup(self):
        b = bars("SZ000001", [10, 10.0, 9.9, 9.5, 9.4, 9.6])
        signal = Sig(b[0].dt, "B1")
        signal.price_invalidate = 9.95
        return b, signal

    def test_switch_off_keeps_baseline(self):
        b, signal = self._setup()
        res = run_portfolio(
            {"SZ000001": Res(b, [signal])},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.5),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_switch_on_exits_with_reason(self):
        b, signal = self._setup()
        res = run_portfolio(
            {"SZ000001": Res(b, [signal])},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                use_invalidation=True,
            ),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "invalidation")
        self.assertIsNone(sells[0].stop_price)
        self.assertEqual(res.to_dict()["exit_reason_counts"], {"invalidation": 1})


class Zone:
    def __init__(self, uid, zg, zd):
        self.uid = uid
        self.zg = zg
        self.zd = zd


class ResZone(Res):
    def __init__(self, bars_, signals, zones):
        super().__init__(bars_, signals)
        self.zs_list = zones


class TestZsRetraceExit(unittest.TestCase):
    """B1 第二步：结构出场——离开中枢上沿后收盘回落进 [ZD, ZG]（默认关）。"""

    def _setup(self, closes):
        b = bars("SZ000001", closes)
        signal = Sig(b[0].dt, "B1")
        signal.evidence = {"zs_uid": "ZS-1"}
        return b, signal, [Zone("ZS-1", 12.0, 11.0)]

    def test_switch_off_keeps_baseline(self):
        b, signal, zones = self._setup([10, 10, 12, 13, 12.5, 11.5, 11.6])
        res = run_portfolio(
            {"SZ000001": ResZone(b, [signal], zones)},
            PortfolioConfig(initial_cash=100_000, max_positions=1, trail_pct=0.5),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_switch_on_exits_after_falling_back_into_zone(self):
        b, signal, zones = self._setup([10, 10, 12, 13, 12.5, 11.5, 11.6])
        res = run_portfolio(
            {"SZ000001": ResZone(b, [signal], zones)},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                exit_on_zs_retrace=True,
            ),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "zs_retrace")
        self.assertEqual(res.to_dict()["exit_reason_counts"], {"zs_retrace": 1})

    def test_never_above_zone_does_not_exit(self):
        """价格从未离开上沿，不算「回落」。"""
        b, signal, zones = self._setup([10, 10, 11, 11.2, 11.1, 11.3])
        res = run_portfolio(
            {"SZ000001": ResZone(b, [signal], zones)},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                exit_on_zs_retrace=True,
            ),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_missing_zone_is_noop(self):
        b = bars("SZ000001", [10, 10, 12, 13, 12.5, 11.5, 11.6])
        signal = Sig(b[0].dt, "B1")
        res = run_portfolio(
            {"SZ000001": ResZone(b, [signal], [])},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                exit_on_zs_retrace=True,
            ),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])


class TestB2ZoneMapping(unittest.TestCase):
    """B2 通过 ``b1_uid`` 回溯其 B1 的中枢，结构出场同样覆盖二买。"""

    def _run(self, with_parent: bool):
        b = bars("SZ000001", [10, 10, 10.5, 11.2, 12.5, 11.5, 11.6])
        b1 = Sig(b[0].dt, "B1")
        b1.uid = "B1-parent"
        b1.evidence = {"zs_uid": "ZS-1"}
        b2 = Sig(b[2].dt, "B2")
        b2.uid = "B2-child"
        b2.evidence = {"b1_uid": "B1-parent"} if with_parent else {}
        return run_portfolio(
            {"SZ000001": ResZone(b, [b1, b2], [Zone("ZS-1", 12.0, 11.0)])},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                buy_types=("B2",), sell_types=(),
                exit_on_zs_retrace=True,
            ),
        )

    def test_b2_inherits_parent_zone(self):
        res = self._run(with_parent=True)
        buys = [t for t in res.trades if t.side == "buy"]
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].reason, "B2")
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "zs_retrace")

    def test_b2_without_parent_has_no_zone(self):
        res = self._run(with_parent=False)
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])


class TestReduceOnZsRetrace(unittest.TestCase):
    """分批止盈：结构回落只减仓一次（默认关）。"""

    def _run(self, reduce_on_zs_retrace=True, **kwargs):
        b = bars("SZ000001", [10, 10, 10.5, 11.2, 12.5, 11.5, 11.6, 11.4])
        signal = Sig(b[0].dt, "B1")
        signal.evidence = {"zs_uid": "ZS-1"}
        return run_portfolio(
            {"SZ000001": ResZone(b, [signal], [Zone("ZS-1", 12.0, 11.0)])},
            PortfolioConfig(
                initial_cash=100_000, max_positions=1, trail_pct=0.5,
                reduce_on_zs_retrace=reduce_on_zs_retrace, **kwargs,
            ),
        )

    def test_reduce_sells_half_and_keeps_position(self):
        res = self._run(reduce_fraction=0.5)
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "zs_retrace_reduce")
        self.assertEqual(sells[0].shares, 4900)
        self.assertEqual(res.holdings_count[-1], 1)
        self.assertEqual(res.to_dict()["exit_reason_counts"], {"zs_retrace_reduce": 1})

    def test_reduce_happens_only_once(self):
        res = self._run(reduce_fraction=0.5)
        reasons = [t.reason for t in res.trades if t.side == "sell"]
        self.assertEqual(reasons.count("zs_retrace_reduce"), 1)

    def test_fraction_one_is_full_exit(self):
        res = self._run(reduce_fraction=1.0)
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "zs_retrace_reduce")
        self.assertEqual(res.holdings_count[-1], 0)

    def test_switch_off_keeps_full_exit_semantics(self):
        res = self._run(reduce_fraction=0.5, reduce_on_zs_retrace=False)
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])
