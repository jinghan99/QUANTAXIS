"""Single-security cash account with Decimal money and dated sellable lots."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class ResearchAccount:
    initial_cash: Decimal
    cash: Decimal = field(init=False)
    lots: list[tuple[date, int]] = field(default_factory=list)
    invested: Decimal = Decimal("0")
    realized_pnl: Decimal = Decimal("0")
    fees_paid: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if not isinstance(self.initial_cash, Decimal) or not self.initial_cash.is_finite() or self.initial_cash <= 0:
            raise ValueError("explicit positive Decimal initial_cash required")
        self.cash = money(self.initial_cash)

    @property
    def quantity(self) -> int:
        return sum(quantity for _, quantity in self.lots)

    def sellable(self, day: date) -> int:
        return sum(quantity for bought, quantity in self.lots if bought < day)

    def buy(self, day: date, quantity: int, price: Decimal, fee: Decimal) -> None:
        if type(quantity) is not int or quantity <= 0 or price <= 0 or fee < 0:
            raise ValueError("invalid buy values")
        debit = money(price * quantity + fee)
        if debit > self.cash:
            raise ValueError("insufficient cash")
        self.cash -= debit
        self.invested += debit
        self.fees_paid += money(fee)
        self.lots.append((day, quantity))

    def sell(self, day: date, quantity: int, price: Decimal, fee: Decimal) -> Decimal:
        if type(quantity) is not int or quantity <= 0 or quantity > self.sellable(day) or price <= 0 or fee < 0:
            raise ValueError("invalid sell or T+1 quantity")
        position_before = self.quantity
        remaining = quantity
        lots = []
        for bought, count in self.lots:
            used = min(count, remaining) if bought < day else 0
            remaining -= used
            if count > used:
                lots.append((bought, count - used))
        cost = money(self.invested * Decimal(quantity) / Decimal(position_before))
        credit = money(price * quantity - fee)
        if credit < 0:
            raise ValueError("fees exceed sale proceeds")
        self.cash += credit
        self.invested -= cost
        self.realized_pnl += credit - cost
        self.fees_paid += money(fee)
        self.lots = lots
        return money(credit - cost)

    def snapshot(self, day: date, close: Decimal) -> dict[str, Any]:
        value = money(close * self.quantity)
        return {"date": day.isoformat(), "cash": str(money(self.cash)), "quantity": self.quantity,
                "sellable_quantity": self.sellable(day), "market_value": str(value),
                "equity": str(money(self.cash + value)), "invested": str(money(self.invested)),
                "realized_pnl": str(money(self.realized_pnl)), "fees_paid": str(money(self.fees_paid))}
