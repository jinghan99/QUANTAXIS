"""Trend Score（100）：均线结构、斜率、动能、摆动高低点。"""
from __future__ import annotations

from typing import Any

from .score_math import linear_slope, ma, macd, make_part, module_result

__all__ = ["score_trend"]


def _swing_points(values: list[float], window: int = 3) -> tuple[list[int], list[int]]:
    highs, lows = [], []
    for index in range(window, len(values) - window):
        segment = values[index - window:index + window + 1]
        if values[index] == max(segment):
            highs.append(index)
        if values[index] == min(segment):
            lows.append(index)
    return highs, lows


def score_trend(bars: list[Any], params: Any) -> dict[str, Any]:
    closes = [float(bar.close) for bar in bars]
    highs = [float(bar.high) for bar in bars]
    lows = [float(bar.low) for bar in bars]
    close = closes[-1] if closes else None
    parts: dict[str, Any] = {}

    ma20, ma60, ma120 = ma(closes, 20), ma(closes, 60), ma(closes, 120)
    if close is None or ma20 is None or ma60 is None:
        parts["ma_structure"] = make_part(0, params.trend_ma, "missing")
    else:
        ratio = 0.0
        ratio += 0.25 if close > ma20 else 0.0
        ratio += 0.25 if ma20 > ma60 else 0.0
        ratio += 0.25 if (ma120 is not None and ma60 > ma120) else 0.0
        slope20 = linear_slope(closes, 20)
        ratio += 0.25 if (slope20 is not None and slope20 > 0) else 0.0
        parts["ma_structure"] = make_part(
            params.trend_ma * ratio, params.trend_ma,
            evidence={"ma20": round(ma20, 4), "ma60": round(ma60, 4),
                      "ma120": None if ma120 is None else round(ma120, 4)})

    slope20 = linear_slope(closes, 20)
    slope60 = linear_slope(closes, 60)
    if slope20 is None or slope60 is None:
        parts["slope"] = make_part(0, params.trend_slope, "missing")
    else:
        ratio = (0.5 if slope20 > 0 else 0.0) + (0.5 if slope60 > 0 else 0.0)
        if slope20 > 0 and slope60 > 0 and slope20 < slope60:
            ratio *= 0.8  # 斜率走弱
        parts["slope"] = make_part(
            params.trend_slope * ratio, params.trend_slope,
            evidence={"slope20": round(slope20, 6), "slope60": round(slope60, 6)})

    dif, _, hist = macd(closes)
    if not hist:
        parts["momentum"] = make_part(0, params.trend_momentum, "missing")
    else:
        recent = hist[-5:]
        positive = sum(1 for value in recent if value > 0)
        ratio = 0.6 * (positive / len(recent))
        ratio += 0.4 if dif and dif[-1] > 0 else 0.0
        parts["momentum"] = make_part(
            params.trend_momentum * ratio, params.trend_momentum,
            evidence={"positive_bars": positive, "dif": round(dif[-1], 6) if dif else None})

    lookback = min(120, len(highs))
    high_seq, low_seq = _swing_points(highs[-lookback:])
    _, low_points = _swing_points(lows[-lookback:])
    if len(high_seq) < 2 or len(low_points) < 2:
        parts["swing_structure"] = make_part(0, params.trend_swing, "missing",
                                             {"highs": len(high_seq), "lows": len(low_points)})
    else:
        higher_high = highs[-lookback:][high_seq[-1]] > highs[-lookback:][high_seq[-2]]
        higher_low = lows[-lookback:][low_points[-1]] > lows[-lookback:][low_points[-2]]
        ratio = (0.5 if higher_high else 0.0) + (0.5 if higher_low else 0.0)
        parts["swing_structure"] = make_part(
            params.trend_swing * ratio, params.trend_swing,
            evidence={"higher_high": bool(higher_high), "higher_low": bool(higher_low)})

    return module_result(parts, params.minimum_completeness)
