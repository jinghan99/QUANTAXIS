"""账户、持仓与撮合约束（T+1、整手、涨跌停）。

只做最小可用实现：单标的、多头、全仓。不接交易网关。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional

from .costs import FeeModel, limit_prices

__all__ = ["Position", "Account", "Trade", "Broker"]


@dataclass
class Position:
    shares: int = 0
    buy_date: Optional[date] = None
    cost: float = 0.0  # 含费用后的持仓成本

    @property
    def empty(self) -> bool:
        return self.shares <= 0


@dataclass
class Trade:
    dt: datetime
    side: str  # buy / sell
    shares: int
    price: float
    amount: float
    fee: float
    reason: str
    signal_uid: str = ""
    symbol: str = ""
    # 止损/移动止损触发时的阈值与持仓期峰值收盘，用于解释退出原因
    stop_price: Optional[float] = None
    peak_price: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "dt": self.dt.isoformat(sep=" "),
            "side": self.side,
            "shares": self.shares,
            "price": round(self.price, 4),
            "amount": round(self.amount, 4),
            "fee": round(self.fee, 4),
            "reason": self.reason,
            "signal_uid": self.signal_uid,
            "stop_price": (None if self.stop_price is None
                           else round(self.stop_price, 4)),
            "peak_price": (None if self.peak_price is None
                           else round(self.peak_price, 4)),
        }


@dataclass
class Account:
    cash: float
    position: Position = field(default_factory=Position)
    trades: List[Trade] = field(default_factory=list)

    def equity(self, price: float) -> float:
        return round(self.cash + self.position.shares * price, 4)


class Broker:
    """最小撮合器：下一交易日开盘价成交，含费用与约束。"""

    def __init__(
        self,
        account: Account,
        fees: FeeModel | None = None,
        limit_ratio: float = 0.10,
        lot: int = 100,
    ) -> None:
        self.account = account
        self.fees = fees or FeeModel()
        self.limit_ratio = limit_ratio
        self.lot = lot

    # ------------------------------------------------------------------
    def buy(
        self,
        dt: datetime,
        open_price: float,
        prev_close: float,
        reason: str = "",
        signal_uid: str = "",
    ) -> Optional[Trade]:
        up, _ = limit_prices(prev_close, self.limit_ratio)
        if open_price >= up - 1e-9:
            return None  # 一字涨停买不进

        price = self.fees.buy_price(open_price)
        lot_cost = price * self.lot
        if lot_cost <= 0 or self.account.cash < lot_cost:
            return None

        shares = int(self.account.cash // lot_cost) * self.lot
        while shares > 0:
            amount = price * shares
            fee = self.fees.buy_fee(amount)
            if amount + fee <= self.account.cash + 1e-9:
                break
            shares -= self.lot
        if shares <= 0:
            return None

        amount = round(price * shares, 4)
        fee = self.fees.buy_fee(amount)
        self.account.cash = round(self.account.cash - amount - fee, 4)
        pos = self.account.position
        total_cost = amount + fee
        pos.cost = round(
            (pos.cost * pos.shares + total_cost) / (pos.shares + shares), 6
        ) if pos.shares else round(total_cost / shares, 6)
        pos.shares += shares
        pos.buy_date = dt.date()

        trade = Trade(dt, "buy", shares, price, amount, fee, reason, signal_uid)
        self.account.trades.append(trade)
        return trade

    # ------------------------------------------------------------------
    def sell(
        self,
        dt: datetime,
        open_price: float,
        prev_close: float,
        reason: str = "",
        signal_uid: str = "",
        stop_price: Optional[float] = None,
        peak_price: Optional[float] = None,
    ) -> Optional[Trade]:
        pos = self.account.position
        if pos.empty:
            return None
        # T+1：当日买入不可卖出
        if pos.buy_date is not None and pos.buy_date >= dt.date():
            return None
        _, down = limit_prices(prev_close, self.limit_ratio)
        if open_price <= down + 1e-9:
            return None  # 一字跌停卖不出

        price = self.fees.sell_price(open_price)
        shares = pos.shares
        amount = round(price * shares, 4)
        fee = self.fees.sell_fee(amount)
        self.account.cash = round(self.account.cash + amount - fee, 4)
        pos.shares = 0
        pos.cost = 0.0
        pos.buy_date = None

        trade = Trade(dt, "sell", shares, price, amount, fee, reason, signal_uid,
                      stop_price=stop_price, peak_price=peak_price)
        self.account.trades.append(trade)
        return trade
