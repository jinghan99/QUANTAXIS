"""Known fee arithmetic, evidence guards and adverse-limit rejection."""
from datetime import date
from decimal import Decimal
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from vpa.components import component
market = component("QAMarket", "execution")


def status(day="2026-10-30"):
    return dict(date=day, listed=True, is_st=False, suspended=False, upper_limit="11", lower_limit="9",
                minimum_buy_lot=100, buy_increment=100, price_tick="0.01", source="contract_fixture",
                available_at=day + "T08:00:00+08:00")


def costs():
    return market.Costs.from_mapping(dict(commission_rate="0.0003", minimum_commission="5",
                                         transfer_rate="0.00001", sell_stamp_rate="0.0005", slippage_bps="5"))


class ExecutionTests(unittest.TestCase):
    def test_hand_calculated_fees_and_tick_rounding(self):
        value = Decimal("10000")
        self.assertEqual(costs().fee("buy", value), Decimal("5.10"))
        self.assertEqual(costs().fee("sell", value), Decimal("10.10"))
        fill = market.opening_fill("buy", dict(date="2026-10-30", open="10", high="10.2", low="9.8"), status(), costs())
        self.assertEqual(fill["price"], Decimal("10.01"))

    def test_limit_suspension_st_and_budget_guards(self):
        bar = dict(date="2026-10-30", open="11", high="11", low="11")
        self.assertEqual(market.opening_fill("buy", bar, status(), costs())["status"], "rejected")
        bar.update(open="10", high="10.2", low="9.8")
        for flag in ("is_st", "suspended"):
            self.assertEqual(market.opening_fill("buy", bar, dict(status(), **{flag: True}), costs())["status"], "rejected")
        self.assertEqual(market.affordable_quantity(Decimal("1000"), Decimal("10"), status(), costs()), 0)
        self.assertEqual(market.affordable_quantity(Decimal("1006"), Decimal("10"), status(), costs()), 100)

    def test_missing_or_untyped_execution_evidence_rejected(self):
        for changes in ({"listed": "true"}, {"minimum_buy_lot": True}, {"upper_limit": "nan"}, {"available_at": "2026-10-30"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                market.validate_status(dict(status(), **changes), date(2026, 10, 30))
        with self.assertRaises(ValueError): market.Costs.from_mapping({})


if __name__ == "__main__": unittest.main()
