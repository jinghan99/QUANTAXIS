"""力度与背驰（v0.2 口径：MACD 柱面积为主、结构前置）。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-8.1 可比性前提
- C-8.2 MACD 柱面积
- C-8.3 面积 ×2 预估（仅预警）
- C-8.5 趋势平均力度
- C-8.7 趋势背驰（c vs b 主判据，c vs a 参考）
- C-8.8 盘整背驰

说明：本模块只做“度量”，是否构成信号由 :mod:`signals` 决定。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

from .params import ChanParams

__all__ = ["ema", "macd", "area", "BiForce", "segment_force", "is_weaker"]


def ema(values: Sequence[float], n: int) -> List[float]:
    """指数移动平均（标准 EMA，首值取原始值）。"""
    if n <= 0:
        raise ValueError("n 必须为正")
    k = 2.0 / (n + 1.0)
    out: List[float] = []
    prev = None
    for v in values:
        prev = float(v) if prev is None else float(v) * k + prev * (1 - k)
        out.append(prev)
    return out


def macd(
    closes: Sequence[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[List[float], List[float], List[float]]:
    """返回 ``(DIF, DEA, HIST)``；``HIST = 2 * (DIF - DEA)``。"""
    ef = ema(closes, fast)
    es = ema(closes, slow)
    dif = [a - b for a, b in zip(ef, es)]
    dea = ema(dif, signal)
    hist = [2.0 * (a - b) for a, b in zip(dif, dea)]
    return dif, dea, hist


def area(hist: Sequence[float], direction: int) -> float:
    """同向柱面积：向上取正柱，向下取负柱（C-8.2）。"""
    if direction > 0:
        return round(sum(h for h in hist if h > 0), 6)
    return round(sum(-h for h in hist if h < 0), 6)


@dataclass
class BiForce:
    """一段走势的力度度量。"""

    power_price: float
    area: float
    avg_force: float
    bars: int
    estimated: bool = False


def segment_force(
    seg,
    hist: Sequence[float],
    bar_count: int,
    direction: int,
    params: ChanParams,
) -> BiForce:
    """计算某段的力度。``hist`` 需与该段的 K 线序列对齐。"""
    a = area(hist, direction)
    bars = max(bar_count, 1)
    avg = round(a / bars, 6)
    estimated = False
    if params.estimate_x2 and len(hist) >= 3:
        tail = hist[-3:]
        shrinking = all(
            abs(tail[i + 1]) < abs(tail[i]) for i in range(len(tail) - 1)
        )
        if shrinking:
            a = round(a * 2.0, 6)
            avg = round(a / bars, 6)
            estimated = True
    return BiForce(
        power_price=round(abs(seg.end_price - seg.start_price), 6),
        area=a,
        avg_force=avg,
        bars=bars,
        estimated=estimated,
    )


def is_weaker(c: BiForce, b: BiForce) -> bool:
    """C-8.7：``c`` 弱于 ``b`` 的判定（面积为主，价差为辅）。"""
    if c.area > 0 and b.area > 0:
        return c.area < b.area
    return c.power_price < b.power_price
