"""撮合约束测试（T+1、整手、涨跌停、资金）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.chan.broker import Account, Broker
from QUANTAXIS.QAStrategy.chan.costs import FeeModel


def dt(day: int) -> datetime:
    return datetime(2024, 1, 1) + timedelta(days=day)


class TestBroker(unittest.TestCase):
    def setUp(self):
        self.account = Account(cash=100_000.0)
        self.broker = Broker(self.account, FeeModel(slippage=0.0), limit_ratio=0.10)

    def test_buy_lot_and_cash(self):
        t = self.broker.buy(dt(1), 10.0, 10.0, "test")
        self.assertIsNotNone(t)
        self.assertEqual(t.shares % 100, 0)
        self.assertGreaterEqual(self.account.cash, 0.0)
        self.assertEqual(self.account.position.shares, t.shares)

    def test_t_plus_one_blocks_same_day_sell(self):
        self.broker.buy(dt(1), 10.0, 10.0)
        self.assertIsNone(self.broker.sell(dt(1), 10.5, 10.0))
        self.assertGreater(self.account.position.shares, 0)

    def test_sell_next_day(self):
        self.broker.buy(dt(1), 10.0, 10.0)
        t = self.broker.sell(dt(2), 10.5, 10.0)
        self.assertIsNotNone(t)
        self.assertEqual(self.account.position.shares, 0)
        self.assertGreater(self.account.cash, 0)

    def test_limit_up_blocks_buy(self):
        # prev_close=10 -> 涨停 11.0
        self.assertIsNone(self.broker.buy(dt(1), 11.0, 10.0))

    def test_limit_down_blocks_sell(self):
        self.broker.buy(dt(1), 10.0, 10.0)
        # 跌停 9.0，开盘即跌停卖不出
        self.assertIsNone(self.broker.sell(dt(2), 9.0, 10.0))
        self.assertGreater(self.account.position.shares, 0)

    def test_insufficient_cash(self):
        poor = Account(cash=500.0)
        b = Broker(poor, FeeModel(slippage=0.0))
        self.assertIsNone(b.buy(dt(1), 10.0, 10.0))

    def test_fees_recorded(self):
        t = self.broker.buy(dt(1), 10.0, 10.0)
        self.assertGreater(t.fee, 0)
        self.assertEqual(len(self.account.trades), 1)


if __name__ == "__main__":
    unittest.main()
