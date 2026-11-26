"""回测闭环测试（信号 → 仓位 → 撮合 → 绩效）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, limit_ratio_for, run_backtest
from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_v1


def make_bars(closes, symbol="TEST"):
    bars = []
    for i, c in enumerate(closes):
        bars.append(
            RawBar(
                symbol=symbol,
                dt=datetime(2024, 1, 1) + timedelta(days=i),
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
    return bars


class FakeSignal:
    def __init__(self, dt, sig_type, invalidate, uid):
        self.dt = dt
        self.type = sig_type
        self.direction = 1 if sig_type.startswith("B") else -1
        self.price_invalidate = invalidate
        self.uid = uid
        self.dt_confirm = dt


class FakeResult:
    def __init__(self, bars, signals):
        self.bars_raw = bars
        self.signals = signals


class TestBacktest(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars([10, 10, 10, 10, 10, 10])
        self.buy = FakeSignal(self.bars[0].dt, "B3", 9.0, "SIG-BUY")
        self.sell = FakeSignal(self.bars[2].dt, "S3", 11.0, "SIG-SELL")

    def test_basic_round_trip(self):
        res = run_backtest(FakeResult(self.bars, [self.buy, self.sell]))
        self.assertEqual(len(res.equity), len(self.bars))
        self.assertEqual(len(res.trades), 2)
        self.assertEqual(res.trades[0].side, "buy")
        self.assertEqual(res.trades[1].side, "sell")
        self.assertGreaterEqual(res.account.cash, 0.0)
        self.assertEqual(res.account.position.shares, 0)
        self.assertEqual(res.metrics.trade_count, 1)
        self.assertIn("total_return", res.metrics.to_dict())

    def test_signal_executes_next_open(self):
        res = run_backtest(FakeResult(self.bars, [self.buy]))
        self.assertEqual(res.trades[0].dt, self.bars[1].dt)

    def test_no_signal_no_trade(self):
        res = run_backtest(FakeResult(self.bars, []))
        self.assertEqual(res.trades, [])
        self.assertEqual(res.metrics.total_return, 0.0)

    def test_limit_up_rejects_buy(self):
        bars = make_bars([10, 11.5, 11.5, 11.5, 11.5, 11.5])
        # 第 2 根开盘 11.5 >= 涨停 11.0，买不进
        res = run_backtest(FakeResult(bars, [self.buy]))
        self.assertEqual(res.trades, [])
        self.assertTrue(any(r["side"] == "buy" for r in res.rejections))

    def test_t_plus_one_in_backtest(self):
        # 买入执行在 bars[1]，卖出信号在 bars[1] 收盘 -> 执行 bars[2] 开盘，
        # 满足 T+1（买入日为 bars[1] 的日期）
        sig_sell = FakeSignal(self.bars[1].dt, "S3", 11.0, "SIG-SELL2")
        res = run_backtest(FakeResult(self.bars, [self.buy, sig_sell]))
        self.assertEqual(len(res.trades), 2)
        self.assertEqual(res.trades[1].dt, self.bars[2].dt)

    def test_stop_loss(self):
        bars = make_bars([10, 10, 10, 8.5, 8.5, 8.5])
        res = run_backtest(
            FakeResult(bars, [self.buy]),
            StrategyConfig(use_stop_loss=True),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "invalidation_stop")
        self.assertAlmostEqual(sells[0].stop_price, 9.0, places=4)
        self.assertAlmostEqual(sells[0].peak_price, 10.0, places=4)

    def test_stop_loss_disabled(self):
        bars = make_bars([10, 10, 10, 8.5, 8.5, 8.5])
        res = run_backtest(
            FakeResult(bars, [self.buy]),
            StrategyConfig(use_stop_loss=False),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_trailing_stop(self):
        bars = make_bars([10, 10, 10, 12, 11.0, 10.5, 10.5])
        res = run_backtest(
            FakeResult(bars, [self.buy]),
            StrategyConfig(stop_mode="trailing", trail_pct=0.08),
        )
        sells = [t for t in res.trades if t.side == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].reason, "trailing_stop")
        self.assertAlmostEqual(sells[0].peak_price, 12.0, places=4)
        self.assertAlmostEqual(sells[0].stop_price, 12.0 * 0.92, places=4)

    def test_buffer_stop_tolerates_small_dip(self):
        # 失效价 9.0，buffer 3% -> 阈值 8.73；收盘 8.9 不应触发
        bars = make_bars([10, 10, 10, 8.9, 8.9, 8.9])
        res = run_backtest(
            FakeResult(bars, [self.buy]),
            StrategyConfig(stop_mode="buffer", stop_buffer=0.03),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])

    def test_exit_on_signal_disabled_holds(self):
        res = run_backtest(
            FakeResult(self.bars, [self.buy, self.sell]),
            StrategyConfig(stop_mode="none", exit_on_signal=False),
        )
        self.assertEqual([t for t in res.trades if t.side == "sell"], [])
        self.assertGreater(res.account.position.shares, 0)

    def test_limit_ratio_by_board(self):
        self.assertAlmostEqual(limit_ratio_for("SH600000"), 0.10)
        self.assertAlmostEqual(limit_ratio_for("SH688981"), 0.20)
        self.assertAlmostEqual(limit_ratio_for("SZ300750"), 0.20)
        self.assertAlmostEqual(limit_ratio_for("SZ301001"), 0.20)
        self.assertAlmostEqual(limit_ratio_for("BJ830799"), 0.30)

    def test_profiles(self):
        self.assertEqual(trading_params().zs_basis, "bi")
        cfg = tuned_v1()
        self.assertEqual(cfg.stop_mode, "trailing")
        self.assertAlmostEqual(cfg.trail_pct, 0.08)

    def test_to_dict(self):
        res = run_backtest(FakeResult(self.bars, [self.buy, self.sell]))
        d = res.to_dict()
        for key in ("metrics", "trades", "equity_curve", "signals_used", "rejections"):
            self.assertIn(key, d)


if __name__ == "__main__":
    unittest.main()


class TestSpec(unittest.TestCase):
    def test_spec_matches_profiles(self):
        from QUANTAXIS.QAStrategy.chan.spec import current_spec
        from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_portfolio, tuned_v1

        spec = current_spec()
        cfg = tuned_v1()
        pcfg = tuned_portfolio()
        params = trading_params()
        self.assertEqual(spec["params_hash"], params.params_hash())
        self.assertEqual(len(spec["params_hash"]), 16)
        self.assertEqual(spec["sizing"]["max_positions"], pcfg.max_positions)
        self.assertAlmostEqual(spec["risk"]["trailing_stop"], cfg.trail_pct)
        self.assertEqual(spec["signals"]["buy"], list(cfg.buy_types))
        self.assertEqual(spec["structure"]["zs_basis"], params.zs_basis)
        self.assertEqual(spec["structure"]["confirm_mode"], params.confirm_mode)
        self.assertTrue(spec["execution"]["t_plus_one"])


class TestRiskSwitches(unittest.TestCase):
    def test_switches_default_off(self):
        from QUANTAXIS.QAStrategy.chan.spec import current_spec

        sw = current_spec()["risk_switches"]
        self.assertEqual(sw["max_daily_entries"]["default"], 0)
        self.assertFalse(sw["stop_on_low"]["default"])
        self.assertEqual(sw["stop_fill"]["default"], "open")
        for key in ("max_daily_entries", "stop_on_low", "stop_fill"):
            self.assertEqual(sw[key]["status"].startswith(("optional", "required")), True)

    def test_spec_has_no_unverified_claim(self):
        from QUANTAXIS.QAStrategy.chan.spec import current_spec

        sw = current_spec()["risk_switches"]
        # 已被日线否决的开关必须标明不得作为默认实现
        self.assertIn("否决", sw["stop_on_low"]["evidence"])
        self.assertIn("artifact", sw["stop_fill"]["evidence"] if "artifact" in sw["stop_fill"]["evidence"]
                      else sw["stop_on_low"]["evidence"])
