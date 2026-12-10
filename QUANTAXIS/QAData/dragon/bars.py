"""Minimal, dependency-free bar model and security identity normalization.

The dragon strategy deliberately avoids pandas in its calculation layer so that
pure tests can run without the heavy scientific stack. ``Bar`` is the only data
structure passed from the read side to the calculation side.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

__all__ = [
    "MARKETS",
    "Bar",
    "market_of",
    "normalize_security_id",
    "split_security_id",
    "to_float",
]

MARKETS = ("SH", "SZ", "BJ")


def to_float(value: Any) -> Optional[float]:
    """Return a finite float or ``None``; never invent a default value."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def market_of(code: str) -> str:
    """Infer the exchange from a six-digit A-share code."""
    text = str(code).strip().upper()
    if text.isdigit():
        text = text.zfill(6)
    if text.startswith(("4", "8")):
        return "BJ"
    if text.startswith("6"):
        return "SH"
    if text.startswith(("0", "1", "2", "3")):
        return "SZ"
    raise ValueError(f"无法从代码推断市场: {code!r}")


def split_security_id(value: str) -> tuple[str, str]:
    """Split ``SH:600000`` / ``SH600000`` / ``600000`` into ``(market, code)``."""
    text = str(value or "").strip().upper().replace("_", ":").replace("-", ":")
    if not text:
        raise ValueError("security_id 不能为空")
    if ":" in text:
        market, code = text.split(":", 1)
        if market not in MARKETS:
            raise ValueError(f"未知市场: {market!r}")
        code = code.strip()
        if not code.isdigit():
            raise ValueError(f"证券代码必须为数字: {code!r}")
        return market, code.zfill(6)
    if text[:2] in MARKETS and text[2:].isdigit():
        return text[:2], text[2:].zfill(6)
    if text.isdigit():
        code = text.zfill(6)
        return market_of(code), code
    raise ValueError(f"无法解析 security_id: {value!r}")


def normalize_security_id(value: str) -> str:
    market, code = split_security_id(value)
    return f"{market}:{code}"


@dataclass(frozen=True)
class Bar:
    """A completed daily bar. Prices are in CNY, ``vol`` in 100-share lots."""

    date: str
    open: float
    high: float
    low: float
    close: float
    vol: float = 0.0
    amount: float = 0.0

    def __post_init__(self) -> None:
        for label, value in (("open", self.open), ("high", self.high),
                             ("low", self.low), ("close", self.close)):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{label} 必须为正数: {value!r}")
        if self.high < self.low:
            raise ValueError(f"high < low: {self.date}")
        if self.close > self.high or self.close < self.low:
            raise ValueError(f"close 不在高低价区间: {self.date}")
        if not math.isfinite(self.vol) or self.vol < 0:
            raise ValueError(f"vol 非法: {self.vol!r}")
        if not math.isfinite(self.amount) or self.amount < 0:
            raise ValueError(f"amount 非法: {self.amount!r}")

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> Optional["Bar"]:
        """Build a bar from a Mongo document; return ``None`` when unusable."""
        values = {key: to_float(doc.get(key)) for key in
                  ("open", "high", "low", "close")}
        if any(value is None for value in values.values()):
            return None
        vol = to_float(doc.get("vol")) or 0.0
        amount = to_float(doc.get("amount")) or 0.0
        date = str(doc.get("date") or "")[:10]
        if not date:
            return None
        try:
            return cls(date=date, open=values["open"], high=values["high"],
                       low=values["low"], close=values["close"],
                       vol=vol, amount=amount)
        except ValueError:
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "vol": self.vol,
            "amount": self.amount,
        }
