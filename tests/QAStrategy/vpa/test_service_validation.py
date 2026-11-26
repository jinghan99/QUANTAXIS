"""Daily backtest admission: the costs/stamp window must stay explicit and dated."""
from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "QUANTAXIS/QAStrategy"))
from vpa.service import validate_request

POLICY = json.loads((ROOT / "QUANTAXIS/QAStrategy/vpa/execution_policy_v1.json").read_text(encoding="utf-8"))
WINDOW_START, WINDOW_END = POLICY["stamp_policy_window"]


def backtest(trade_start: str, end_date: str = "2026-11-06") -> dict:
    return {"security_id": "SH:600000", "start_date": "2020-01-02", "end_date": end_date,
            "kind": "backtest", "mode": "retrospective_reconstruction",
            "trade_start": trade_start, "initial_cash": "100000",
            "maximum_position_fraction": "0.2", "maximum_holding_sessions": 20,
            "costs": dict(POLICY["costs"])}


class BacktestCostsWindowTests(unittest.TestCase):
    def test_window_start_is_admitted(self):
        request = validate_request(backtest(WINDOW_START), POLICY, task=False)
        self.assertEqual(request["trade_start"], WINDOW_START)
        self.assertEqual(request["initial_cash"], "100000")

    def test_earlier_trade_start_reports_requested_and_admitted_window(self):
        with self.assertRaises(ValueError) as caught:
            validate_request(backtest("2020-01-02"), POLICY, task=False)
        message = str(caught.exception)
        self.assertIn("costs policy not admitted", message)
        self.assertIn("2020-01-02", message)
        self.assertIn(WINDOW_START, message)
        self.assertIn(WINDOW_END, message)

    def test_end_date_after_window_is_rejected(self):
        policy = dict(POLICY, stamp_policy_window=[WINDOW_START, "2023-12-29"])
        with self.assertRaises(ValueError) as caught:
            validate_request(backtest(WINDOW_START), policy, task=False)
        self.assertIn("costs policy not admitted", str(caught.exception))

    def test_incomplete_costs_are_still_rejected_inside_the_window(self):
        payload = backtest(WINDOW_START)
        payload["costs"] = {"commission_rate": "0.0003"}
        with self.assertRaises(ValueError):
            validate_request(payload, POLICY, task=False)


if __name__ == "__main__":
    unittest.main()
