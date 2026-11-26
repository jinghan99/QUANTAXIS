"""笔的划分（旧笔 / 新笔）。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-4.1 旧笔成立
- C-4.2 新笔成立
- C-4.3 同性质分型的取舍（由 :mod:`fx` 完成）
- C-4.4 笔的延伸（由增量引擎完成，本模块只负责“已成笔”）
- C-4.8 笔的唯一性

本模块不做“最后一笔改写”，那是增量引擎
(:mod:`QUANTAXIS.QAIndicator.chan.engine`) 的职责。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Sequence

from .bars import NewBar
from .fx import FX
from .params import ChanParams

__all__ = ["BI", "find_bis", "bi_power"]


@dataclass
class BI:
    """笔。``direction``：1 向上 / -1 向下。"""

    direction: int
    fx_a: FX
    fx_b: FX
    fxs: List[FX]
    bars: List[NewBar]
    high: float
    low: float
    power_price: float
    length: int

    @property
    def sdt(self) -> datetime:
        return self.fx_a.dt

    @property
    def edt(self) -> datetime:
        return self.fx_b.dt

    @property
    def start_price(self) -> float:
        return self.fx_a.fx

    @property
    def end_price(self) -> float:
        return self.fx_b.fx

    def __repr__(self) -> str:  # pragma: no cover
        arrow = "↑" if self.direction > 0 else "↓"
        return (
            f"BI({arrow} {self.sdt:%Y-%m-%d} -> {self.edt:%Y-%m-%d}, "
            f"{self.start_price:.2f} -> {self.end_price:.2f})"
        )


def bi_power(a: FX, b: FX) -> float:
    """价差力度（C-8 的 ``power_price`` 口径）。"""
    return round(abs(b.fx - a.fx), 6)


def _raw_idx(fx: FX) -> int:
    """分型极值所在 NewBar 的首个原始 K 线索引；未知返回 -1。"""
    elems = fx.elements[1].elements
    if not elems:
        return -1
    return elems[0].idx


def _more_extreme(a: FX, b: FX) -> bool:
    """``b`` 是否比 ``a`` 更极端（同向分型比较）。"""
    if a.mark != b.mark:
        return False
    if a.is_top:
        return b.high > a.high
    return b.low < a.low


def _valid_pair(a: FX, b: FX, mode: str, params: ChanParams) -> bool:
    if a.mark == b.mark:
        return False

    # 不共用 K 线：b 的首根必须在 a 的末根之后
    if b.pos - a.pos < 3:
        return False

    # 顶必须高于底
    if a.is_top:
        if b.fx >= a.fx:
            return False
    else:
        if b.fx <= a.fx:
            return False

    if mode == "old":
        # C-4.1：至少 1 根独立 K 线；成笔 K 线数 >= min_bi_len（默认 7）
        min_gap = max(4, params.min_bi_len - 3)
        if b.pos - a.pos < min_gap:
            return False
        return True

    # C-4.2：新笔，极值 K 线之间（不含两端）至少 3 根原始 K 线
    ra, rb = _raw_idx(a), _raw_idx(b)
    if ra >= 0 and rb >= 0 and rb - ra < 4:
        return False
    return True


def _extend_bi(bi: BI, fx: FX, bars: Sequence[NewBar]) -> None:
    """把已确认笔的终点延伸到更极端的同向分型（C-4.4）。"""
    bi.fx_b = fx
    bi.fxs = list(bi.fxs) + [fx]
    end = min(fx.pos + 1, len(bars) - 1)
    bi.bars = list(bars[max(bi.fx_a.pos - 1, 0) : end + 1])
    bi.high = max(b.high for b in bi.bars)
    bi.low = min(b.low for b in bi.bars)
    bi.power_price = bi_power(bi.fx_a, fx)
    bi.length = len(bi.bars)


def find_bis(
    bars: Sequence[NewBar],
    fxs: Sequence[FX],
    params: ChanParams | None = None,
) -> List[BI]:
    """按口径把分型序列连接成笔序列。

    采用“枢轴”语义：

    - 枢轴永远是最后一笔的终点（或首个分型），因此相邻笔必然共享端点；
    - 同向更极端的分型会**延伸**上一笔（C-4.4），而不是另起一笔；
    - 反向且满足距离/价格条件时才确认新笔（C-4.1 / C-4.2）。
    """
    if params is None:
        params = ChanParams()
    mode = params.bi_mode

    out: List[BI] = []
    if not fxs:
        return out

    pivot = fxs[0]
    for fx in fxs[1:]:
        if fx.mark == pivot.mark:
            if _more_extreme(pivot, fx):
                if out and out[-1].fx_b is pivot:
                    _extend_bi(out[-1], fx, bars)
                pivot = fx
            continue

        if not _valid_pair(pivot, fx, mode, params):
            continue

        start = max(pivot.pos - 1, 0)
        end = min(fx.pos + 1, len(bars) - 1)
        bi_bars = list(bars[start : end + 1])
        out.append(
            BI(
                direction=1 if fx.fx > pivot.fx else -1,
                fx_a=pivot,
                fx_b=fx,
                fxs=[pivot, fx],
                bars=bi_bars,
                high=max(b.high for b in bi_bars),
                low=min(b.low for b in bi_bars),
                power_price=bi_power(pivot, fx),
                length=len(bi_bars),
            )
        )
        pivot = fx

    return out
