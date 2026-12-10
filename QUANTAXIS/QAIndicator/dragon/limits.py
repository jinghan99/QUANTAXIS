"""A-share daily limit-price rules.

Board ratios follow the post-2020 A-share rules used by the repository
(``QAStrategy/chan/backtest.py``): main board 10%, ChiNext/STAR 20%, Beijing
30%, main-board ST 5%. ST detection is a *name prefix* proxy and is therefore
not historical PIT; callers must surface that limitation.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from QUANTAXIS.QAData.dragon.bars import Bar, split_security_id

__all__ = ["is_limit_down", "is_limit_up", "limit_prices", "limit_ratio",
           "round_price", "st_name"]


def round_price(value: float) -> float:
    """Round to cents with half-up, matching exchange price grids."""
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def st_name(name: Optional[str]) -> bool:
    text = str(name or "").strip().upper().replace(" ", "")
    return text.startswith("ST") or text.startswith("*ST") or text.startswith("SST")


def limit_ratio(security_id: str, name: Optional[str] = None) -> float:
    market, code = split_security_id(security_id)
    if market == "BJ":
        return 0.30
    if market == "SH" and code.startswith("688"):
        return 0.20
    if market == "SZ" and code.startswith(("300", "301")):
        return 0.20
    if st_name(name):
        return 0.05
    return 0.10


def limit_prices(prev_close: float, ratio: float) -> tuple[float, float]:
    if prev_close <= 0:
        raise ValueError("prev_close 必须为正数")
    if not 0 < ratio < 1:
        raise ValueError("ratio 必须在 (0, 1) 内")
    return round_price(prev_close * (1 + ratio)), round_price(prev_close * (1 - ratio))


def is_limit_up(bar: Bar, prev_close: float, ratio: float,
                epsilon: float = 0.005) -> bool:
    up, _ = limit_prices(prev_close, ratio)
    return bar.close >= up - epsilon


def is_limit_down(bar: Bar, prev_close: float, ratio: float,
                  epsilon: float = 0.005) -> bool:
    _, down = limit_prices(prev_close, ratio)
    return bar.close <= down + epsilon
