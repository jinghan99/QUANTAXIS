"""K 线与包含关系处理。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-1.1 K 线有效性
- C-2.1 包含关系定义
- C-2.2 合并方向判定
- C-2.3 合并公式
- C-2.4 处理顺序（非传递性）
- C-2.6 合并后的内部结构

设计要点
--------
1. 只处理**相邻**两根 K 线的包含关系，严格按时间顺序迭代。
2. ``NewBar`` 保留其包含的全部原始 K 线，不截断。
3. ``open/close`` 取合并区间首根开盘、末根收盘，不按阴阳重置
   （与 czsc 的实现不同，理由见 C-2.3）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, List, Sequence, Tuple

__all__ = [
    "RawBar",
    "NewBar",
    "validate_bars",
    "remove_include",
    "to_new_bars",
]


@dataclass
class RawBar:
    """原始 K 线。``idx`` 为在原始序列中的位置，供新笔口径计算使用。"""

    symbol: str
    dt: datetime
    open: float
    high: float
    low: float
    close: float
    vol: float = 0.0
    amount: float = 0.0
    freq: str = "D"
    idx: int = -1

    def as_tuple(self) -> Tuple[datetime, float, float, float, float]:
        return (self.dt, self.open, self.high, self.low, self.close)


@dataclass
class NewBar:
    """去包含后的 K 线。``elements`` 为被合并的原始 K 线序列。"""

    dt: datetime
    open: float
    high: float
    low: float
    close: float
    vol: float = 0.0
    amount: float = 0.0
    elements: List[RawBar] = field(default_factory=list)
    direction: int = 0  # 1 向上 / -1 向下 / 0 未知

    @classmethod
    def from_raw(cls, bar: RawBar, direction: int = 0) -> "NewBar":
        return cls(
            dt=bar.dt,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            vol=bar.vol,
            amount=bar.amount,
            elements=[bar],
            direction=direction,
        )

    @property
    def range(self) -> float:
        return max(self.high - self.low, 0.0)

    def __repr__(self) -> str:  # pragma: no cover - 便于调试
        return (
            f"NewBar({self.dt:%Y-%m-%d %H:%M}, "
            f"h={self.high:.3f}, l={self.low:.3f}, n={len(self.elements)})"
        )


# ----------------------------------------------------------------------
# 校验
# ----------------------------------------------------------------------
def validate_bars(bars: Sequence[RawBar]) -> None:
    """校验 K 线序列（C-1.1）。任一条不满足即抛 ``ValueError``。"""
    prev_dt = None
    for i, bar in enumerate(bars):
        if bar.low > min(bar.open, bar.close) or bar.high < max(bar.open, bar.close):
            raise ValueError(f"K 线 #{i} OHLC 非法：{bar}")
        if bar.high < bar.low:
            raise ValueError(f"K 线 #{i} high < low：{bar}")
        if bar.vol < 0:
            raise ValueError(f"K 线 #{i} vol < 0：{bar}")
        if prev_dt is not None and bar.dt <= prev_dt:
            raise ValueError(f"K 线 #{i} 时间非递增：{prev_dt} -> {bar.dt}")
        prev_dt = bar.dt


# ----------------------------------------------------------------------
# 包含关系
# ----------------------------------------------------------------------
def _contains(k1: NewBar, k2: NewBar) -> bool:
    """C-2.1：仅相邻两根，且高低点完全包含。"""
    return (k1.high <= k2.high and k1.low >= k2.low) or (
        k1.high >= k2.high and k1.low <= k2.low
    )


def _resolve_direction(k1: NewBar, k2: NewBar, last_dir: int = 0) -> int:
    """C-2.2：先用 high 比较，相等再看 low，全等则沿用上一次方向。"""
    if k2.high > k1.high:
        return 1
    if k2.high < k1.high:
        return -1
    if k2.low > k1.low:
        return 1
    if k2.low < k1.low:
        return -1
    return last_dir or 1


def remove_include(
    k1: NewBar,
    k2: NewBar,
    k3: RawBar,
    last_dir: int = 0,
) -> Tuple[bool, NewBar]:
    """处理 ``k2`` 与 ``k3`` 的包含关系。

    参数
    ----
    k1 : 前一根（已去包含）
    k2 : 当前最后一根（已去包含）
    k3 : 新到的原始 K 线
    last_dir : 用于 high/low 完全相等时的方向兜底

    返回
    ----
    (是否发生合并, 新的 K 线)
    """
    direction = _resolve_direction(k1, k2, last_dir)
    has_include = _contains(k2, NewBar.from_raw(k3))

    if not has_include:
        return False, NewBar.from_raw(k3, direction)

    if direction > 0:
        high = max(k2.high, k3.high)
        low = max(k2.low, k3.low)
    else:
        high = min(k2.high, k3.high)
        low = min(k2.low, k3.low)

    elements = list(k2.elements) + [k3]
    merged = NewBar(
        dt=k3.dt,
        open=elements[0].open,
        high=high,
        low=low,
        close=k3.close,
        vol=sum(x.vol for x in elements),
        amount=sum(x.amount for x in elements),
        elements=elements,
        direction=direction,
    )
    return True, merged


def to_new_bars(bars: Sequence[RawBar]) -> List[NewBar]:
    """把原始 K 线序列转换为去包含序列（C-2.4 顺序迭代）。"""
    if not bars:
        return []

    out: List[NewBar] = [NewBar.from_raw(bars[0])]
    for bar in bars[1:]:
        if len(out) < 2:
            out.append(NewBar.from_raw(bar, out[-1].direction))
            continue
        merged, nb = remove_include(out[-2], out[-1], bar, last_dir=out[-1].direction)
        if merged:
            out[-1] = nb
        else:
            out.append(nb)
    return out
