"""Second-wave factors S1–S10 (A-wave quality + washout + ignition).

"A wave" is detected heuristically from completed bars: the highest close in
the lookback window, the lowest close before it, and the lowest close after it.
This is deliberately simple and explainable; it is not a wave-counting engine.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar
from .limits import is_limit_down, is_limit_up, limit_ratio
from .series import safe_div

__all__ = ["second_wave"]


def _mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def second_wave(
    bars: Sequence[Bar],
    security_id: str,
    *,
    name: Optional[str] = None,
    lookback: int = 120,
    min_gain: float = 0.50,
    retrace_low: float = 0.382,
    retrace_high: float = 0.50,
    require_volume: bool = True,
) -> dict[str, Any]:
    usable = list(bars[-max(20, lookback):])
    if len(usable) < 20:
        return {"status": "unavailable", "reason": "日线不足 20 根", "state": "none",
                "factors": {}, "A": {}, "washout": {}}
    closes = [bar.close for bar in usable]
    # Exclude the last bar so a breakout bar does not become its own A-wave high.
    a_high_idx = max(range(len(closes) - 1), key=lambda index: closes[index])
    a_low_idx = min(range(a_high_idx + 1), key=lambda index: closes[index])
    after = range(a_high_idx, len(closes))
    w_low_idx = min(after, key=lambda index: closes[index])
    a_high = closes[a_high_idx]
    a_low = closes[a_low_idx]
    w_low = closes[w_low_idx]
    if a_high <= a_low or w_low_idx < a_high_idx:
        return {"status": "unavailable", "reason": "无法识别 A 浪", "state": "none",
                "factors": {}, "A": {}, "washout": {}}

    ratio = limit_ratio(security_id, name)
    a_bars = usable[a_low_idx:a_high_idx + 1]
    a_flags = []
    for previous, current in zip(a_bars, a_bars[1:]):
        a_flags.append({
            "limit_up": is_limit_up(current, previous.close, ratio),
            "gap": current.open > previous.high,
            "amount": current.amount,
        })
    a_days = max(1, len(a_bars) - 1)
    limit_ratio_a = safe_div(sum(1 for item in a_flags if item["limit_up"]), a_days) or 0.0
    gaps = sum(1 for item in a_flags if item["gap"])
    gain = a_high / a_low - 1
    retrace = safe_div(a_high - w_low, a_high - a_low) or 0.0
    washout = usable[a_high_idx + 1:]
    a_amounts = [bar.amount for bar in a_bars if bar.amount > 0]
    w_amounts = [bar.amount for bar in washout if bar.amount > 0]
    shrink = safe_div(_mean(w_amounts) or 0.0, _mean(a_amounts) or 0.0)
    last = usable[-1]
    previous = usable[-2]
    amount_window = [bar.amount for bar in usable[-20:] if bar.amount > 0]
    amount_ma20 = _mean(amount_window)
    price_breakout = last.close > a_high
    volume_ok = bool(amount_ma20 and last.amount > 1.5 * amount_ma20)
    breakout = price_breakout and (volume_ok if require_volume else True)
    lower_zone = last.close <= a_low + 0.5 * (a_high - a_low)
    ignition = (is_limit_up(last, previous.close, ratio) and lower_zone
                and retrace_low <= retrace <= retrace_high)
    post_limit_down = (is_limit_down(previous, usable[-3].close, ratio)
                       and previous.close > 0 and last.close / previous.close - 1 <= -0.05)
    body = abs(last.close - last.open)
    lower_shadow = min(last.open, last.close) - last.low
    long_lower = lower_shadow > 2 * max(body, 1e-9) and lower_zone

    eligible = gain >= min_gain and retrace_low <= retrace <= retrace_high
    if eligible and breakout:
        state = "breakout"
    elif eligible and (ignition or post_limit_down or long_lower):
        state = "triggered"
    elif gain >= min_gain and retrace_low <= retrace <= 0.70 and len(washout) >= 3:
        state = "washing"
    else:
        state = "none"

    return {
        "status": "available",
        "as_of": last.date,
        "state": state,
        "eligible": eligible,
        "A": {
            "low_date": usable[a_low_idx].date,
            "high_date": usable[a_high_idx].date,
            "low": a_low,
            "high": a_high,
            "gain": round(gain, 6),
            "days": a_days,
            "limit_ratio": round(limit_ratio_a, 6),
            "gaps": gaps,
        },
        "washout": {
            "low_date": usable[w_low_idx].date,
            "low": w_low,
            "days": len(washout),
            "retrace": round(retrace, 6),
            "volume_shrink": None if shrink is None else round(shrink, 6),
        },
        "factors": {
            "S1_A_gain": round(gain, 6),
            "S2_A_limit_ratio": round(limit_ratio_a, 6),
            "S3_A_gaps": gaps,
            "S4_retrace": round(retrace, 6),
            "S5_washout_days": len(washout),
            "S6_volume_shrink": None if shrink is None else round(shrink, 6),
            "S7_price_breakout": price_breakout,
            "S7_volume_ok": volume_ok,
            "S7_breakout": breakout,
            "S8_ignition": ignition,
            "S9_post_limit_down": post_limit_down,
            "S10_long_lower_shadow": long_lower,
        },
        "conditions": {
            "gain_ok": gain >= min_gain,
            "retrace_in_zone": retrace_low <= retrace <= retrace_high,
            "volume_ok": volume_ok,
            "eligible": eligible,
        },
        "methodology": [
            "A 浪：回看窗口内最高收盘、其前最低收盘、其后最低收盘（启发式，非波浪计数）",
            "S4 回撤比例=(A高-W低)/(A高-A低)，目标 0.382–0.50",
            "S7 突破 A 浪高点且放量（成交额 > 1.5×20日均额）；S8 洗盘区下轨涨停点火；S9 跌停次日再跌>=5%；S10 长下影",
        ],
    }
