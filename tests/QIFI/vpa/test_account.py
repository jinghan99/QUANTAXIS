"""Decimal cash conservation and dated T+1 lots; not real trading evidence."""
from datetime import date, timedelta
from decimal import Decimal
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from vpa.components import component
ResearchAccount = component("QIFI", "account").ResearchAccount


class AccountTests(unittest.TestCase):
    def test_roundtrip_cash_and_fees_conserve(self):
        account = ResearchAccount(Decimal("10000"))
        day = date(2026, 10, 29)
        account.buy(day, 100, Decimal("10"), Decimal("5"))
        self.assertEqual(account.cash, Decimal("8995"))
        self.assertEqual(account.sellable(day), 0)
        self.assertEqual(account.sellable(day + timedelta(days=1)), 100)
        pnl = account.sell(day + timedelta(days=1), 100, Decimal("11"), Decimal("5"))
        self.assertEqual(pnl, Decimal("90"))
        self.assertEqual(account.cash, Decimal("10090"))
        self.assertEqual(account.fees_paid, Decimal("10"))
        self.assertEqual(account.quantity, 0)
        self.assertEqual(account.invested, 0)

    def test_same_day_sell_and_overspending_leave_account_unchanged(self):
        account = ResearchAccount(Decimal("10000"))
        day = date(2026, 10, 29)
        account.buy(day, 100, Decimal("10"), Decimal("5"))
        before = account.snapshot(day, Decimal("10"))
        with self.assertRaises(ValueError): account.sell(day, 100, Decimal("10"), Decimal("5"))
        with self.assertRaises(ValueError): account.buy(day, 10000, Decimal("10"), Decimal("5"))
        self.assertEqual(account.snapshot(day, Decimal("10")), before)


if __name__ == "__main__": unittest.main()
