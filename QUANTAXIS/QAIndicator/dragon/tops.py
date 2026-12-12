"""Top-risk factors T1–T9 (daily-bar approximations of the book's signals).

T10/T11 (intraday cliff /失控分时) need minute data and are deliberately not
fabricated here; callers must report them as unavailable.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar
from .series import atr, rolling_min, sma, stdev

__all__ = ["top_signals"]

HARD_SIGNALS = ("T1_T2_unrecovered", "T5_bearish_engulf")  # v2：T9 不再是硬信号


def _ret(bars: Sequence[Bar]) -> list[Optional[float]]:
    result: list[Optional[float]] = [None]
    for previous, current in zip(bars, bars[1:]):
        result.append(current.close / previous.close - 1 if previous.close > 0 else None)
    return result


def top_signals(bars: Sequence[Bar], *, lookback: int = 60,
                hard_signals: Sequence[str] | None = None) -> dict[str, Any]:
    usable = list(bars[-max(3, lookback):])
    if len(usable) < 3:
        return {"status": "unavailable", "reason": "日线不足 3 根", "signals": {},
                "risk_score": None, "hard_signals": []}
    closes = [bar.close for bar in usable]
    rets = _ret(usable)
    last = usable[-1]
    previous = usable[-2]
    pc = previous.close
    pos = last.close / max(closes[-60:]) if closes else None
    ma10 = sma(closes, 10)[-1]
    atr20 = atr(usable, 20)
    body = abs(last.close - last.open)
    upper = last.high - max(last.open, last.close)
    lower = min(last.open, last.close) - last.low

    recent = [value for value in rets[-2:] if value is not None]
    t1 = len(recent) == 2 and all(value <= -0.06 for value in recent)
    t2 = 0.0
    if t1:
        drop_close = usable[-3].close if len(usable) >= 3 else pc
        recovered = any(bar.close > drop_close for bar in usable[-5:])
        t2 = 1.0 if not recovered else 0.0
    t3 = 1.0 if (pc > 0 and (last.high - last.low) / pc > 0.08
                  and body / pc < 0.02 and pos is not None and pos > 0.90) else 0.0
    t4 = 1.0 if (atr20 and max(upper, lower) > 2 * atr20
                 and pos is not None and pos > 0.90) else 0.0
    prior_up = len(usable) >= 6 and usable[-6].close > 0 and last.close / usable[-6].close - 1 > 0.10
    t5 = 1.0 if (prior_up and last.open > previous.close
                 and last.close < previous.open) else 0.0
    ratio = stdev([value for value in rets[-5:] if value is not None])
    base = stdev([value for value in rets[-20:] if value is not None])
    t6 = 1.0 if (ratio is not None and base not in (None, 0) and ratio / base > 1.5) else 0.0
    amounts = [bar.amount for bar in usable[-20:] if bar.amount > 0]
    amount_ma = sum(amounts) / len(amounts) if amounts else None
    t7 = 1.0 if (amount_ma and last.amount / amount_ma > 3
                 and pos is not None and pos > 0.90) else 0.0
    min_window = rolling_min(closes, min(60, len(closes)))[-1]
    t8_available = len(closes) >= 20 and min_window is not None
    t8 = 1.0 if (t8_available and last.close / min_window - 1 > 1.00) else 0.0
    t9 = 1.0 if (prior_up and ma10 is not None and last.close < ma10) else 0.0

    signals = {
        "T1_consecutive_big_down": t1,
        "T2_unrecovered": t2,
        "T3_long_shadow_small_body": t3,
        "T4_extreme_shadow": t4,
        "T5_bearish_engulf": t5,
        "T6_rhythm_break": t6,
        "T7_volume_climax": t7,
        "T8_runup_exhaustion": t8,
        "T9_below_ma10": t9,
    }
    # 权重合计 1.0；T9 作为普通风险项计入（v2 起不再是硬信号）
    risk = (0.20 * float(t1) + 0.15 * t2 + 0.15 * t3 + 0.10 * t4
            + 0.10 * t5 + 0.05 * t6 + 0.05 * t7 + 0.10 * t8
            + 0.10 * float(t9 and prior_up))
    enabled = set(hard_signals) if hard_signals is not None else set(HARD_SIGNALS)
    hard = []
    if "T1_T2_unrecovered" in enabled and t1 and t2:
        hard.append("T1_T2_unrecovered")
    if "T5_bearish_engulf" in enabled and t5:
        hard.append("T5_bearish_engulf")
    if "T9_below_ma10" in enabled and t9 and prior_up:
        hard.append("T9_below_ma10")
    return {
        "status": "available",
        "as_of": last.date,
        "signals": signals,
        "risk_score": round(risk, 6),
        "hard_signals": hard,
        "position_proxy": pos,
        "unavailable": [] if t8_available else ["T8: 历史不足 20 根，未计算涨幅透支"],
        "methodology": [
            "T1 连续两根跌幅<=-6%；T2 大跌后 5 根内未收复跌前收盘",
            "T3 高位长影线小实体；T4 单根影线>2×ATR20 且高位",
            "T5 乌云盖顶；T6 5 日波动/20 日波动>1.5；T7 量能>3×MA20 且高位",
            "T8 近 60 日（不足则用现有窗口）低点以来涨幅>100%；T9 上涨段后跌破 MA10",
            "T10/T11 分时信号未计算（需分钟数据）；T12 停牌/监管需公告数据",
        ],
    }
