"""Real rule/execution composition on constructed data, never market validation."""
from datetime import datetime
from pathlib import Path
import json
import unittest

from tests.QAData.vpa.test_contract import PARAMETERS, fixture, with_bar
from tests.QAMarket.vpa.test_execution import status
from vpa.backtest import run_backtest
from vpa.features import prepare_bars
from vpa.replay import frames


class BacktestTests(unittest.TestCase):
    def setUp(self):
        self.context, self.stock = fixture(periods=145, slope=0.002)
        self.stock = with_bar(self.stock, index=120, open=30, high=33, low=29, close=32, volume=1500000)
        self.stock = with_bar(self.stock, index=121, open=32, high=33, low=31.6, close=32.5, volume=1000000)
        self.bars = prepare_bars(self.context, self.stock, PARAMETERS)
        root = Path(__file__).resolve().parents[3]
        self.policy = json.loads((root / "QUANTAXIS/QAStrategy/vpa/execution_policy_v1.json").read_text(encoding="utf-8"))
        self.request = dict(security_id=self.stock.security_id, trade_start=self.context.trading_dates[119].isoformat(),
                            initial_cash="100000", maximum_position_fraction="0.2", maximum_holding_sessions=20,
                            mode="retrospective_reconstruction",
                            costs=dict(commission_rate="0", minimum_commission="0", transfer_rate="0", sell_stamp_rate="0", slippage_bps="0"))
        daily = [dict(status(day.isoformat()), upper_limit="100", lower_limit="1") for day in self.context.trading_dates]
        self.reference = dict(kind="execution", environment="dev", security_id=self.stock.security_id,
                              source="constructed_contract_fixture", source_url="https://fixture.invalid/not-market-data",
                              data_version="fixture_only", available_at=self.context.decision_time.isoformat(), daily_status=daily)

    def run_model(self, reference=None, cancel=lambda: False):
        return run_backtest(self.bars, PARAMETERS, self.policy, self.request,
                            self.reference if reference is None else reference, self.context.decision_time,
                            [], self.stock.raw_bars, cancel, lambda done, total: None)

    def test_confirmed_entry_uses_later_raw_session_and_cash_is_marked(self):
        result = self.run_model()
        self.assertEqual(result["status"], "completed")
        filled = [trade for trade in result["trades"] if trade["status"] == "filled"]
        self.assertTrue(any(trade["side"] == "buy" for trade in filled), result)
        for trade in filled:
            self.assertGreater(trade["date"], trade["signal_date"])
            original = self.stock.raw_bars.loc[self.stock.raw_bars.date == datetime.fromisoformat(trade["date"]).date()].iloc[0]
            self.assertAlmostEqual(float(trade["price"]), float(original.open), delta=0.011)
        self.assertFalse(result["production_eligible"])
        self.assertEqual(result["execution_quality"], "research_approximation_daily_open")
        self.assertEqual(len(result["equity_curve"]), 26)

    def test_missing_execution_cannot_generate_returns(self):
        result = run_backtest(self.bars, PARAMETERS, self.policy, self.request, None,
                              self.context.decision_time, [], self.stock.raw_bars, lambda: False, lambda a, b: None)
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("metrics", result)
        self.assertFalse(result["trades"])

    def test_cancellation_and_corporate_actions_remain_distinct(self):
        self.assertEqual(self.run_model(cancel=lambda: True)["status"], "cancelled")
        action = dict(date=self.request["trade_start"], category=1, fenhong=1)
        result = run_backtest(self.bars, PARAMETERS, self.policy, self.request, self.reference,
                              self.context.decision_time, [action], self.stock.raw_bars, lambda: False, lambda a, b: None)
        self.assertEqual(result["status"], "unsupported")
        self.assertNotIn("metrics", result)

    def test_frame_prefix_is_independent_of_later_candles(self):
        expected = next(frames(self.bars.iloc[:125], PARAMETERS))
        changed = self.bars.copy()
        changed.loc[125:, "high"] = 10000
        actual = next(frames(changed, PARAMETERS))
        self.assertEqual(actual, expected)
        self.assertEqual(actual["date"], self.context.trading_dates[119].isoformat())


if __name__ == "__main__": unittest.main()
