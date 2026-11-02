"""Conservative next-session open matching using explicit daily trading evidence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo


def decimal_value(value: Any, label: str, minimum: Decimal = Decimal("0")) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError(f"{label}: explicit finite decimal required")
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{label}: invalid decimal") from exc
    if not result.is_finite() or result < minimum:
        raise ValueError(f"{label}: out of range")
    return result


@dataclass(frozen=True)
class Costs:
    commission_rate: Decimal
    minimum_commission: Decimal
    transfer_rate: Decimal
    sell_stamp_rate: Decimal
    slippage_bps: Decimal

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> Costs:
        names = {"commission_rate", "minimum_commission", "transfer_rate", "sell_stamp_rate", "slippage_bps"}
        if not isinstance(values, dict) or set(values) != names:
            raise ValueError("complete explicit costs required")
        result = cls(**{key: decimal_value(value, key) for key, value in values.items()})
        if (max(result.commission_rate, result.transfer_rate, result.sell_stamp_rate) > Decimal("0.1")
                or result.slippage_bps > 1000):
            raise ValueError("costs outside research bounds")
        return result

    def fee(self, side: str, value: Decimal) -> Decimal:
        commission = max(value * self.commission_rate, self.minimum_commission)
        transfer = value * self.transfer_rate
        stamp = value * self.sell_stamp_rate if side == "sell" else Decimal("0")
        return sum(part.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                   for part in (commission, transfer, stamp))


def validate_status(row: dict[str, Any], day: date) -> None:
    required = {"date", "listed", "is_st", "suspended", "upper_limit", "lower_limit",
                "minimum_buy_lot", "buy_increment", "price_tick", "source", "available_at"}
    if not isinstance(row, dict) or not required.issubset(row) or row["date"] != day.isoformat():
        raise ValueError("daily execution evidence missing or identity/date mismatch")
    if any(type(row[key]) is not bool for key in ("listed", "is_st", "suspended")):
        raise ValueError("explicit listing/ST/suspension booleans required")
    if (not isinstance(row["source"], str) or not row["source"].strip()
            or not isinstance(row["available_at"], str)
            or datetime.fromisoformat(row["available_at"]).utcoffset() is None):
        raise ValueError("daily execution source and aware availability required")
    for key in ("minimum_buy_lot", "buy_increment"):
        if type(row[key]) is not int or row[key] <= 0:
            raise ValueError("explicit positive trading units required")
    low = decimal_value(row["lower_limit"], "lower_limit", Decimal("0.000001"))
    high = decimal_value(row["upper_limit"], "upper_limit", Decimal("0.000001"))
    tick = decimal_value(row["price_tick"], "price_tick", Decimal("0.000001"))
    if high < low or tick > high:
        raise ValueError("invalid daily limits/tick")


def validate_reference(reference: dict[str, Any], security_id: str, days: list[date],
                       decision_time: datetime, mode: str) -> dict[str, dict[str, Any]]:
    if reference.get("kind") != "execution" or reference.get("security_id") != security_id:
        raise ValueError("execution reference identity/kind mismatch")
    for key in ("source", "source_url", "data_version", "available_at"):
        if not isinstance(reference.get(key), str) or not reference[key].strip():
            raise ValueError("execution reference field missing: " + key)
    available = datetime.fromisoformat(reference["available_at"])
    if available.utcoffset() is None or available > decision_time:
        raise ValueError("execution reference was not available at decision time")
    daily = reference.get("daily_status")
    if not isinstance(daily, list) or not 1 <= len(daily) <= 2000:
        raise ValueError("bounded nonempty daily_status required")
    by_day = {row["date"]: row for row in daily}
    if len(by_day) != len(daily):
        raise ValueError("duplicate daily execution evidence")
    for day in days:
        row = by_day.get(day.isoformat())
        if row is None:
            raise ValueError("missing daily execution evidence: " + day.isoformat())
        validate_status(row, day)
        available = datetime.fromisoformat(row["available_at"])
        boundary = datetime.combine(day, time(9, 30), ZoneInfo("Asia/Shanghai")) if mode == "pit" else decision_time
        if available > boundary:
            raise ValueError("daily execution evidence not known before the required decision")
    return by_day


def opening_fill(side: str, bar: dict[str, Any], status: dict[str, Any],
                 costs: Costs) -> dict[str, Any]:
    if side not in ("buy", "sell"):
        raise ValueError("buy/sell side required")
    day = date.fromisoformat(str(bar["date"]))
    validate_status(status, day)
    if not status["listed"] or status["suspended"]:
        return {"status": "rejected", "reason": "unlisted_or_suspended"}
    # ST requires a separately admitted policy; never silently use ordinary limits.
    if status["is_st"]:
        return {"status": "rejected", "reason": "st_outside_v1_execution_policy"}
    low, high = Decimal(str(status["lower_limit"])), Decimal(str(status["upper_limit"]))
    opening = decimal_value(bar["open"], "open", Decimal("0.000001"))
    if (side == "buy" and opening >= high) or (side == "sell" and opening <= low):
        return {"status": "rejected", "reason": "opening_at_adverse_price_limit"}
    if opening < low or opening > high:
        raise ValueError("RAW open outside evidenced daily limits")
    sign = Decimal("1") if side == "buy" else Decimal("-1")
    tick = Decimal(str(status["price_tick"]))
    price = opening * (1 + sign * costs.slippage_bps / Decimal("10000"))
    price = (price / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * tick
    # Missing intraday order sequence cannot establish a fill outside the daily range.
    if not max(low, Decimal(str(bar["low"]))) <= price <= min(high, Decimal(str(bar["high"]))):
        return {"status": "rejected", "reason": "slippage_price_outside_observed_range"}
    return {"status": "filled", "price": price,
            "assumption": "daily_open_plus_declared_slippage_not_queue_reconstruction"}


def affordable_quantity(budget: Decimal, price: Decimal, status: dict[str, Any], costs: Costs) -> int:
    increment, minimum = status["buy_increment"], status["minimum_buy_lot"]
    quantity = int((budget / price).to_integral_value(rounding=ROUND_FLOOR))
    quantity = minimum + ((quantity - minimum) // increment) * increment if quantity >= minimum else 0
    while quantity >= minimum and price * quantity + costs.fee("buy", price * quantity) > budget:
        quantity -= increment
    return quantity if quantity >= minimum else 0
