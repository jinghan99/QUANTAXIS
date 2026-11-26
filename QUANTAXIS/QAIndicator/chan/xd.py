"""线段划分（特征序列法）。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-5.1 线段成立（奇数笔 ≥3，前三笔严格重叠）
- C-5.2 方向（首尾同向）
- C-5.3 特征序列（与线段方向相反的笔）
- C-5.4 特征元素包含处理（第一、二元素不处理）
- C-5.5 缺口（严格不等式）
- C-5.6 无缺口结束（出现对应分型即结束）
- C-5.7 有缺口结束（本实现只下降一层）
- C-5.8 被笔破坏仅作告警
- C-5.10 标准化（保留 raw / std 两套端点）

算法
----
对候选线段（首 3 笔重叠），逐笔向后延伸：

- 向上线段：下一根同向笔必须创新高，且其间的向下笔不跌破前一根向上笔的低点；
- 向下线段：对称。

这等价于在特征序列上寻找顶/底分型（C-5.6）。一旦条件不满足，
线段在当前极值处结束；若一直满足到数据末尾，则线段为未完成
（``unresolved=True``）。

C-5.7 的“有缺口需第二特征序列确认”本版只下降一层（Q3 裁定）：
缺口只记录在 ``gap`` 字段，不改变结束判定，避免递归导致不可复现。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Sequence

from .bi import BI
from .params import ChanParams

__all__ = ["XD", "build_xds", "overlap3"]


@dataclass
class XD:
    """线段。``std_*`` 为标准化后的端点，``raw_*`` 为原始端点。"""

    direction: int
    bis: List[BI]
    sdt: datetime
    edt: datetime
    high: float
    low: float
    raw_start: float
    raw_end: float
    std_start: float
    std_end: float
    index: int
    start_pos: int = 0
    end_pos: int = 0
    gap: bool = False
    unresolved: bool = False
    broken_by_bi: bool = False

    @property
    def start_price(self) -> float:
        return self.std_start

    @property
    def end_price(self) -> float:
        return self.std_end

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "direction": self.direction,
            "sdt": self.sdt.isoformat(sep=" "),
            "edt": self.edt.isoformat(sep=" "),
            "start": round(self.std_start, 4),
            "end": round(self.std_end, 4),
            "high": round(self.high, 4),
            "low": round(self.low, 4),
            "bi_count": len(self.bis),
            "gap": self.gap,
            "unresolved": self.unresolved,
            "broken_by_bi": self.broken_by_bi,
        }


def overlap3(bis: Sequence[BI]) -> bool:
    """C-5.1：前三笔严格重叠（``max(low) < min(high)``）。"""
    if len(bis) < 3:
        return False
    top = min(b.high for b in bis[:3])
    bottom = max(b.low for b in bis[:3])
    return top > bottom


def _gap_between(a: BI, b: BI) -> bool:
    """C-5.5：两个特征元素无重合区间。"""
    return a.high < b.low or b.high < a.low


def _can_extend(bis: Sequence[BI], end: int, direction: int) -> bool:
    """判断线段能否从 ``end`` 延伸到 ``end+2``（中间隔一笔反向笔）。"""
    if end + 2 >= len(bis):
        return False
    nxt = bis[end + 2]
    mid = bis[end + 1]
    prev_same = bis[end]
    if nxt.direction != direction or mid.direction == direction:
        return False

    if direction > 0:
        # 新高 + 回调不破前一同向笔的低点
        return nxt.high > prev_same.high and mid.low > prev_same.low
    # 新低 + 反弹不破前一同向笔的高点
    return nxt.low < prev_same.low and mid.high < prev_same.high


def _find_end(bis: Sequence[BI], start: int, direction: int) -> tuple[int, bool, bool]:
    """返回 ``(结束笔索引, 是否有缺口, 是否未完成)``。"""
    end = start + 2
    while _can_extend(bis, end, direction):
        end += 2

    unresolved = end >= len(bis) - 1
    gap = False
    if end + 1 < len(bis):
        gap = _gap_between(bis[end - 1], bis[end + 1])
    return end, gap, unresolved


def _broken_by_bi(seg_bis: Sequence[BI], direction: int) -> bool:
    """C-5.8：仅作告警，不决定线段结束。"""
    if len(seg_bis) < 3:
        return False
    start_extreme = seg_bis[0].high if direction < 0 else seg_bis[0].low
    for bi in seg_bis[2:]:
        if bi.direction == -direction:
            if direction > 0 and bi.low < start_extreme:
                return True
            if direction < 0 and bi.high > start_extreme:
                return True
    return False


def build_xds(bis: Sequence[BI], params: ChanParams | None = None) -> List[XD]:
    """把笔序列划分为线段序列（线段之间共享端点笔）。"""
    if params is None:
        params = ChanParams()

    out: List[XD] = []
    i = 0
    n = len(bis)
    while i + 2 < n:
        if not overlap3(bis[i : i + 3]):
            # 保持方向奇偶性：线段必须首尾同向，跳过 1 笔会让方向翻转
            i += 2
            continue

        direction = bis[i].direction
        end, gap, unresolved = _find_end(bis, i, direction)
        if end <= i + 1:
            i += 2
            continue

        seg = list(bis[i : end + 1])
        if (len(seg) % 2) == 0:  # 理论上不会发生（步长为 2）
            seg = seg[:-1]
            end -= 1

        highs = [b.high for b in seg]
        lows = [b.low for b in seg]
        if direction > 0:
            std_start, std_end = min(lows), max(highs)
        else:
            std_start, std_end = max(highs), min(lows)

        out.append(
            XD(
                direction=direction,
                bis=seg,
                sdt=seg[0].sdt,
                edt=seg[-1].edt,
                high=max(highs),
                low=min(lows),
                raw_start=seg[0].start_price,
                raw_end=seg[-1].end_price,
                std_start=std_start,
                std_end=std_end,
                index=i,
                start_pos=max(seg[0].fx_a.pos - 1, 0),
                end_pos=seg[-1].fx_b.pos + 1,
                gap=gap,
                unresolved=unresolved,
                broken_by_bi=_broken_by_bi(seg, direction),
            )
        )
        i = end + 1

    return out
