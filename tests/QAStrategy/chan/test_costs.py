"""成本与涨跌停价测试。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.costs import FeeModel, limit_prices


class TestCosts(unittest.TestCase):
    def test_buy_fee_min_commission(self):
        f = FeeModel()
        # 1000 元：佣金 0.25 -> 取最低 5
        self.assertAlmostEqual(f.buy_fee(1000.0), 5.0 + 1000.0 * 0.00001, places=4)

    def test_sell_fee_includes_stamp(self):
        f = FeeModel()
        amount = 100_000.0
        expected = amount * 0.00025 + amount * 0.00001 + amount * 0.0005
        self.assertAlmostEqual(f.sell_fee(amount), expected, places=4)

    def test_slippage(self):
        f = FeeModel(slippage=0.001)
        self.assertAlmostEqual(f.buy_price(10.0), 10.01, places=4)
        self.assertAlmostEqual(f.sell_price(10.0), 9.99, places=4)

    def test_limit_prices(self):
        up, down = limit_prices(10.0, 0.10)
        self.assertAlmostEqual(up, 11.0, places=2)
        self.assertAlmostEqual(down, 9.0, places=2)

    def test_limit_prices_st_ratio(self):
        up, down = limit_prices(10.0, 0.05)
        self.assertAlmostEqual(up, 10.5, places=2)
        self.assertAlmostEqual(down, 9.5, places=2)


if __name__ == "__main__":
    unittest.main()
