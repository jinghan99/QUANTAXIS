"""中枢识别与升级。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-6.1 构成段（线段优先、笔降级）
- C-6.2 ZG/ZD（前两个同向 Z 段）
- C-6.3 GG / G / DD / D / ZZ
- C-6.4 有效性
- C-6.5 延伸
- C-6.6 扩展
- C-6.7 新生
- C-6.8 升级判据（overlap 为主，count9 为辅）
- C-6.9 中枢监视器 Z_n
- C-6.10 / C-6.11 ID 与区间不可变
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Sequence

from .params import ChanParams

__all__ = ["ZS", "build_zs_seq", "z_n", "zs_overlap"]


def _high(seg) -> float:
    return float(seg.high)


def _low(seg) -> float:
    return float(seg.low)


@dataclass
class ZS:
    """中枢。``segments`` 为构成该中枢的次级别走势段。"""

    segments: List[object]
    sdt: datetime
    edt: datetime
    sdir: int
    edir: int
    zg: float
    zd: float
    zz: float
    gg: float
    dd: float
    start_index: int
    end_index: int
    uid: str
    basis: str = "bi"
    level: int = 1
    upgrade_by: str = ""
    is_open: bool = False
    z_n: List[float] = field(default_factory=list)

    @property
    def seg_cnt(self) -> int:
        return len(self.segments)

    @property
    def height(self) -> float:
        return self.zg - self.zd

    def contains_price(self, price: float) -> bool:
        return self.zd <= price <= self.zg

    def to_dict(self) -> dict:
        return {
            "uid": self.uid,
            "basis": self.basis,
            "level": self.level,
            "upgrade_by": self.upgrade_by,
            "is_open": self.is_open,
            "sdt": self.sdt.isoformat(sep=" "),
            "edt": self.edt.isoformat(sep=" "),
            "sdir": self.sdir,
            "edir": self.edir,
            "zg": round(self.zg, 4),
            "zd": round(self.zd, 4),
            "zz": round(self.zz, 4),
            "gg": round(self.gg, 4),
            "dd": round(self.dd, 4),
            "seg_cnt": self.seg_cnt,
            "z_n": [round(x, 4) for x in self.z_n],
        }


def _overlap3(segs: Sequence) -> bool:
    if len(segs) < 3:
        return False
    top = min(_high(s) for s in segs[:3])
    bottom = max(_low(s) for s in segs[:3])
    return top > bottom


def _intersects(seg, zg: float, zd: float) -> bool:
    return _high(seg) > zd and _low(seg) < zg


def _calc_range(segs: Sequence, mode: str) -> tuple[float, float]:
    if mode == "first3" or len(segs) < 3:
        zg = min(_high(s) for s in segs[:3])
        zd = max(_low(s) for s in segs[:3])
        return zg, zd

    # first2_z：取前两个“同向” Z 段（通常为第 1、3 段）
    s0, s2 = segs[0], segs[2]
    d0 = getattr(s0, "direction", 1)
    d2 = getattr(s2, "direction", 1)
    if d0 == d2:
        return min(_high(s0), _high(s2)), max(_low(s0), _low(s2))
    zg = min(_high(s) for s in segs[:3])
    zd = max(_low(s) for s in segs[:3])
    return zg, zd


def build_zs_seq(
    segments: Sequence,
    params: ChanParams | None = None,
    basis: str = "bi",
    uid_prefix: str = "ZS",
    start_seq: int = 0,
) -> List[ZS]:
    """把连续走势段划分为中枢序列。

    判定逻辑：连续 3 段重叠即尝试建立中枢；后续段只要与 ``[zd, zg]``
    有交集就计入延伸；一旦完全离开则结束当前中枢。
    """
    if params is None:
        params = ChanParams()

    out: List[ZS] = []
    seq = start_seq
    i = 0
    n = len(segments)

    while i + 2 < n:
        if not _overlap3(segments[i : i + 3]):
            i += 1
            continue

        zg, zd = _calc_range(segments[i : i + 3], params.zs_mode)
        if zg <= zd:
            i += 1
            continue

        j = i + 3
        while j < n and _intersects(segments[j], zg, zd):
            j += 1
        # 一旦出现完全离开的走势段，中枢立即终结；离开段之后的回抽
        # 属于新结构（三买/新中枢），不得再回头延伸旧中枢，否则已锁定
        # 的中枢会随未来数据变化（重画）。

        segs = list(segments[i:j])
        gg = max(_high(s) for s in segs)
        dd = min(_low(s) for s in segs)
        zs = ZS(
            segments=segs,
            sdt=segs[0].sdt,
            edt=segs[-1].edt,
            sdir=getattr(segs[0], "direction", 1),
            edir=getattr(segs[-1], "direction", 1),
            zg=zg,
            zd=zd,
            zz=(zg + zd) / 2.0,
            gg=gg,
            dd=dd,
            start_index=i,
            end_index=j - 1,
            uid=f"{uid_prefix}-{seq:05d}",
            basis=basis,
            # 若“离开段”本身就是最后一根走势段，它仍可能延伸，不能据此
            # 宣告中枢已结束；标记为 open，等后续走势段确认后再锁定。
            is_open=(j >= n - 1),
        )
        zs.z_n = z_n(zs)
        out.append(zs)
        seq += 1
        i = j

    _apply_upgrade(out, params)
    return out


def z_n(zs: ZS, limit: int = 9) -> List[float]:
    """中枢监视器（C-6.9）：每段次级震荡区间中点。"""
    vals: List[float] = []
    for seg in zs.segments:
        mid = (_high(seg) + _low(seg)) / 2.0
        vals.append(round(mid, 6))
        if len(vals) >= limit:
            break
    return vals


def zs_overlap(a: ZS, b: ZS) -> bool:
    """两个中枢的区间是否重叠（用于趋势/盘整判定）。"""
    return not (b.zd > a.zg or b.zg < a.zd)


def _apply_upgrade(zs_list: List[ZS], params: ChanParams) -> None:
    """C-6.6 / C-6.8：区间不重叠但波动区间相交 → 扩展升级。"""
    for prev, cur in zip(zs_list, zs_list[1:]):
        if params.upgrade_by == "count9":
            if cur.seg_cnt >= 9:
                # 本级别中枢保持 level=1；高级别中枢应在 _apply_upgrade 外单独合成
                cur.upgrade_by = "count9"
            continue

        range_overlap = not (cur.dd > prev.gg or cur.gg < prev.dd)
        interval_overlap = zs_overlap(prev, cur)
        if range_overlap and not interval_overlap:
            # C-6.6：只标记升级关系，不再把 level 链式 +1
            cur.upgrade_by = "overlap"
        elif cur.seg_cnt >= 9:
            cur.upgrade_by = "count9"
