"""分型识别与强度评分。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-3.1 顶分型
- C-3.2 底分型
- C-3.3 分型交替（同向只保留更极端者）
- C-3.4 相邻价格约束
- C-3.5 / C-3.6 强度评分（规则档位为主、加权为辅）
- C-3.7 分型不单独产生交易信号
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Sequence

from .bars import NewBar
from .params import ChanParams

__all__ = ["FX", "find_fxs", "check_fx", "fx_grade"]


@dataclass
class FX:
    """分型。``fx`` 为顶（high）或底（low）的价格。"""

    dt: datetime
    mark: str  # "G" 顶 / "D" 底
    high: float
    low: float
    fx: float
    strength: float
    grade: str
    pos: int  # 在 NewBar 序列中的位置（中间那根）
    elements: List[NewBar] = field(default_factory=list)

    @property
    def is_top(self) -> bool:
        return self.mark == "G"


def _body(bar: NewBar) -> float:
    return abs(bar.close - bar.open)


def _safe_div(a: float, b: float) -> float:
    return a / b if abs(b) > 1e-12 else 0.0


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def fx_grade(strength: float) -> str:
    """按 0.33 / 0.66 分档（C-3.5）。"""
    if strength >= 0.66:
        return "strong"
    if strength >= 0.33:
        return "normal"
    return "weak"


def _contains(k1: NewBar, k3: NewBar) -> bool:
    return (k1.high <= k3.high and k1.low >= k3.low) or (
        k1.high >= k3.high and k1.low <= k3.low
    )


def _top_strength(k1: NewBar, k2: NewBar, k3: NewBar, w: Sequence[float]) -> float:
    rng = max(k2.high - k2.low, 1e-12)
    no_inc = 0.0 if _contains(k1, k3) else 1.0
    upper_shadow = _clip((k2.high - max(k2.open, k2.close)) / rng)
    close_pos = _clip((k2.close - k2.low) / rng)
    break_first = 1.0 if (k3.low < k1.low and k3.close <= (k1.high + k1.low) / 2) else 0.0
    body_ratio = _clip(_safe_div(_body(k2), max(_body(k1), 1e-12)) / 2.0)
    score = (
        w[0] * no_inc
        + w[1] * upper_shadow
        + w[2] * (1.0 - close_pos)
        + w[3] * break_first
        + w[4] * body_ratio
    )
    return round(_clip(score), 6)


def _bottom_strength(k1: NewBar, k2: NewBar, k3: NewBar, w: Sequence[float]) -> float:
    rng = max(k2.high - k2.low, 1e-12)
    no_inc = 0.0 if _contains(k1, k3) else 1.0
    lower_shadow = _clip((min(k2.open, k2.close) - k2.low) / rng)
    close_pos = _clip((k2.close - k2.low) / rng)
    break_first = 1.0 if (k3.high > k1.high and k3.close >= (k1.high + k1.low) / 2) else 0.0
    body_ratio = _clip(_safe_div(_body(k2), max(_body(k1), 1e-12)) / 2.0)
    score = (
        w[0] * no_inc
        + w[1] * lower_shadow
        + w[2] * close_pos
        + w[3] * break_first
        + w[4] * body_ratio
    )
    return round(_clip(score), 6)


def check_fx(
    k1: NewBar,
    k2: NewBar,
    k3: NewBar,
    pos: int,
    weights: Sequence[float] = (0.20, 0.25, 0.25, 0.15, 0.15),
) -> FX | None:
    """判定三根去包含 K 线是否构成分型（C-3.1 / C-3.2）。"""
    if k1.high < k2.high > k3.high and k1.low < k2.low > k3.low:
        s = _top_strength(k1, k2, k3, weights)
        return FX(
            dt=k2.dt,
            mark="G",
            high=k2.high,
            low=k2.low,
            fx=k2.high,
            strength=s,
            grade=fx_grade(s),
            pos=pos,
            elements=[k1, k2, k3],
        )
    if k1.low > k2.low < k3.low and k1.high > k2.high < k3.high:
        s = _bottom_strength(k1, k2, k3, weights)
        return FX(
            dt=k2.dt,
            mark="D",
            high=k2.high,
            low=k2.low,
            fx=k2.low,
            strength=s,
            grade=fx_grade(s),
            pos=pos,
            elements=[k1, k2, k3],
        )
    return None


def _keep_more_extreme(a: FX, b: FX) -> FX:
    """C-3.3：同向分型保留更极端者；相等比实体；再相等取先出现。"""
    if a.mark != b.mark:
        return b
    if b.is_top:
        if b.high > a.high:
            return b
        if b.high < a.high:
            return a
    else:
        if b.low < a.low:
            return b
        if b.low > a.low:
            return a
    body_a = _body(a.elements[1])
    body_b = _body(b.elements[1])
    if body_b > body_a:
        return b
    return a


def _price_constraint_ok(prev: FX, cur: FX) -> bool:
    """C-3.4：顶的中枢低点不低于前底的低点；底的高点不高于前顶的高点。"""
    if cur.is_top:
        return cur.elements[1].low >= prev.elements[1].low
    return cur.elements[1].high <= prev.elements[1].high


def find_fxs(
    bars: Sequence[NewBar],
    params: ChanParams | None = None,
    enforce_price_constraint: bool = True,
) -> List[FX]:
    """识别分型序列（顶底交替 + 价格约束）。

    参数
    ----
    bars : 去包含后的 K 线序列
    params : 口径参数，默认使用 ``ChanParams()``
    enforce_price_constraint : 是否启用 C-3.4 约束，默认 ``True``
    """
    if params is None:
        params = ChanParams()

    raw: List[FX] = []
    for i in range(1, len(bars) - 1):
        fx = check_fx(
            bars[i - 1],
            bars[i],
            bars[i + 1],
            pos=i,
            weights=params.fx_weights,
        )
        if fx is not None:
            raw.append(fx)

    out: List[FX] = []
    for fx in raw:
        if not out:
            out.append(fx)
            continue
        last = out[-1]
        if fx.mark == last.mark:
            out[-1] = _keep_more_extreme(last, fx)
            continue
        if enforce_price_constraint and not _price_constraint_ok(last, fx):
            # 不满足相邻价格约束则丢弃当前分型（记录在 FX 上不可见，由调用方审计）
            continue
        out.append(fx)
    return out
