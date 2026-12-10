"""Market-regime factors M1–M9 from a daily cross-section.

The book replaces the bull/bear axis with a "money-making effect" axis. This
module only computes the observable breadth/limit/volume factors; the state
labels are explicit and never silently promoted.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from .series import median, percentile_rank

__all__ = ["compute_regime"]

STATES = ("offense", "neutral", "defense")
STATE_LABELS = {"offense": "进攻", "neutral": "中性", "defense": "防守"}


def _ratio(numerator: int, denominator: int) -> Optional[float]:
    return numerator / denominator if denominator else None


def compute_regime(
    cross_section: Sequence[dict[str, Any]],
    *,
    amount_history: Optional[Sequence[float]] = None,
    index_close: Optional[float] = None,
    index_ma20: Optional[float] = None,
    index_ma60: Optional[float] = None,
) -> dict[str, Any]:
    """Compute M1–M9 and a defensive/neutral/offensive state.

    ``cross_section`` rows need ``ret`` (float), ``limit_up``/``limit_down``
    (bool), ``amount`` (float, CNY) and ``consec_limit`` (int). Missing values
    are treated as unavailable for that row, not as zero successes.
    """
    rows = [row for row in cross_section if isinstance(row, dict)]
    valid = [row for row in rows if isinstance(row.get("ret"), (int, float))]
    total = len(valid)
    up = sum(1 for row in valid if row["ret"] > 0)
    down = sum(1 for row in valid if row["ret"] < 0)
    limit_up = sum(1 for row in rows if row.get("limit_up") is True)
    limit_down = sum(1 for row in rows if row.get("limit_down") is True)
    consec = [int(row.get("consec_limit") or 0) for row in rows]
    amounts = [float(row.get("amount") or 0.0) for row in rows
               if isinstance(row.get("amount"), (int, float))]

    m1 = _ratio(up, total)
    m2 = median([float(row["ret"]) for row in valid])
    m3 = limit_up
    m4 = limit_down
    m5 = max(consec) if consec else 0
    m6 = median([float(row["ret"]) for row in rows
                 if row.get("yesterday_limit_up") is True]) if any(
        row.get("yesterday_limit_up") is True for row in rows) else None
    touched = sum(1 for row in rows if row.get("touched_limit_up") is True)
    m7 = _ratio(sum(1 for row in rows
                    if row.get("touched_limit_up") is True
                    and row.get("limit_up") is not True), touched) if touched else None
    m8 = None
    if amount_history:
        current = sum(amounts)
        m8 = percentile_rank(current, [float(value) for value in amount_history])
    m9 = None
    if index_close is not None and index_ma20 is not None and index_ma60 is not None:
        m9 = bool(index_close >= index_ma20 >= index_ma60)

    if (m1 is not None and m1 >= 0.60 and m3 > m4 and m5 >= 3
            and (m8 is None or m8 >= 0.60) and (m9 is None or m9)):
        state = "offense"
    elif ((m1 is not None and m1 < 0.30) or m4 > m3 or m9 is False):
        state = "defense"
    else:
        state = "neutral"

    factors = {
        "M1": m1, "M2": m2, "M3": m3, "M4": m4, "M5": m5,
        "M6": m6, "M7": m7, "M8": m8, "M9": m9,
    }
    return {
        "state": state,
        "label": STATE_LABELS[state],
        "factors": factors,
        "breadth": {"total": total, "up": up, "down": down,
                    "limit_up": limit_up, "limit_down": limit_down},
        "methodology": [
            "M1 上涨家数占比；M2 涨跌幅中位数；M3/M4 涨停/跌停家数",
            "M5 连板高度；M6 昨日涨停今日表现；M7 炸板率（日线近似）",
            "M8 成交额分位；M9 指数均线结构",
            "状态阈值：进攻 M1>=0.60 且 M3>M4 且 M5>=3；防守 M1<0.30 或 M4>M3 或指数跌破 MA60",
            "M8/M9 缺数据时为 null，不参与状态判定，不伪造数值",
        ],
    }
