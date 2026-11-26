"""三评分体系共用数学与打包工具（纯函数）。"""
from __future__ import annotations

from datetime import date
from math import isfinite
from typing import Any, Optional, Sequence

__all__ = [
    "BUY_TYPES",
    "linear_slope",
    "ma",
    "macd",
    "make_part",
    "module_result",
    "latest_buy_signal",
]

BUY_TYPES = ("B1", "B2", "B3")


def _mean(values: Sequence[float]) -> Optional[float]:
    usable = [float(value) for value in values if value is not None and isfinite(float(value))]
    return sum(usable) / len(usable) if usable else None


def ma(values: Sequence[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    window = values[-period:]
    if any(not isfinite(float(value)) for value in window):
        return None
    return sum(window) / period


def linear_slope(values: Sequence[float], period: int) -> Optional[float]:
    """最后 ``period`` 个值的线性回归斜率（按价格单位/根）。"""
    if len(values) < period or period < 2:
        return None
    window = [float(value) for value in values[-period:]]
    if any(not isfinite(value) for value in window):
        return None
    n = len(window)
    mean_x = (n - 1) / 2
    mean_y = sum(window) / n
    denominator = sum((index - mean_x) ** 2 for index in range(n))
    if denominator <= 0:
        return None
    numerator = sum((index - mean_x) * (value - mean_y) for index, value in enumerate(window))
    return numerator / denominator


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26,
         signal: int = 9) -> tuple[list[float], list[float], list[float]]:
    def ema(values: Sequence[float], period: int) -> list[float]:
        alpha = 2 / (period + 1)
        out: list[float] = []
        previous = None
        for value in values:
            previous = float(value) if previous is None else alpha * float(value) + (1 - alpha) * previous
            out.append(previous)
        return out

    if len(closes) < slow:
        return [], [], []
    fast_ema, slow_ema = ema(closes, fast), ema(closes, slow)
    dif = [a - b for a, b in zip(fast_ema, slow_ema)]
    dea = ema(dif, signal)
    hist = [(a - b) * 2 for a, b in zip(dif, dea)]
    return dif, dea, hist


def make_part(score: float, maximum: float, status: str = "available",
              evidence: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    value = max(0.0, min(float(maximum), float(score)))
    return {
        "score": round(value, 2),
        "max": float(maximum),
        "status": status,
        "evidence": evidence or {},
    }


def module_result(parts: dict[str, dict[str, Any]], minimum_completeness: float) -> dict[str, Any]:
    total = round(sum(item["score"] for item in parts.values()), 2)
    maximum = sum(item["max"] for item in parts.values())
    available = sum(item["max"] for item in parts.values() if item["status"] == "available")
    completeness = round(available / maximum, 4) if maximum else 0.0
    status = "completed" if completeness >= 1.0 else (
        "insufficient" if completeness < minimum_completeness else "partial")
    return {
        "score": total,
        "max": maximum,
        "completeness": completeness,
        "status": status,
        "parts": parts,
    }


def latest_buy_signal(chan_result: Any, as_of: date, lookback_bars: int) -> Optional[dict[str, Any]]:
    """最近 ``lookback_bars`` 根内已确认的买点（B1/B2/B3）。"""
    bars = list(getattr(chan_result, "bars_raw", []) or [])
    if not bars:
        return None
    index = {bar.dt.date(): i for i, bar in enumerate(bars)}
    last_index = len(bars) - 1
    candidates = []
    for signal in getattr(chan_result, "signals", []) or []:
        if getattr(signal, "type", "") not in BUY_TYPES or getattr(signal, "direction", 0) <= 0:
            continue
        confirmed = getattr(signal, "dt_confirm", None)
        if confirmed is None or confirmed.date() > as_of:
            continue
        position = index.get(confirmed.date())
        if position is None or last_index - position > lookback_bars:
            continue
        candidates.append((position, signal))
    if not candidates:
        return None
    position, signal = max(candidates, key=lambda item: item[0])
    return {
        "signal": signal,
        "type": signal.type,
        "position": position,
        "age_bars": last_index - position,
        "confirmed_on": signal.dt_confirm.date(),
        "price_trigger": float(getattr(signal, "price_trigger", 0.0) or 0.0),
        "price_invalidate": float(getattr(signal, "price_invalidate", 0.0) or 0.0),
    }
