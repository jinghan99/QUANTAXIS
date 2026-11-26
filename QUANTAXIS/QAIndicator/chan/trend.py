"""走势类型判定（盘整 / 上涨 / 下跌）。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-7.1 盘整（只含 1 个本级别中枢）
- C-7.2 趋势（≥2 个同向且震荡区间不重叠）
- C-7.3 走势分解唯一性
- C-7.5 级别

算法
----
1. 相邻中枢区间重叠 → 先合并为“中枢簇”（对应中枢延伸/扩展后的同级别盘整）。
2. 中枢簇之间按高低关系判定方向：后簇整体高于前簇 → 上涨；低于 → 下跌。
3. 方向一致的连续簇合并为一段趋势；单簇即盘整。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Sequence

from .zs import ZS, zs_overlap

__all__ = ["Trend", "classify_trends"]


@dataclass
class Trend:
    """一段走势类型。"""

    kind: str  # 盘整 / 上涨 / 下跌
    zs_list: List[ZS]
    sdt: datetime
    edt: datetime
    level: int = 1

    @property
    def zs_count(self) -> int:
        return len(self.zs_list)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "level": self.level,
            "sdt": self.sdt.isoformat(sep=" "),
            "edt": self.edt.isoformat(sep=" "),
            "zs_count": self.zs_count,
            "zs": [z.uid for z in self.zs_list],
        }


def _direction(prev_cluster: Sequence[ZS], cur_cluster: Sequence[ZS]) -> int:
    prev, cur = prev_cluster[-1], cur_cluster[0]
    if cur.zd > prev.zg:
        return 1
    if cur.zg < prev.zd:
        return -1
    return 0


def classify_trends(zs_list: Sequence[ZS]) -> List[Trend]:
    """把中枢序列合并为走势类型序列。"""
    if not zs_list:
        return []

    # 1) 区间重叠的中枢合并为一个簇
    clusters: List[List[ZS]] = [[zs_list[0]]]
    for zs in zs_list[1:]:
        if zs_overlap(clusters[-1][-1], zs):
            clusters[-1].append(zs)
        else:
            clusters.append([zs])

    # 2) 按方向把簇连成趋势
    groups: List[List[List[ZS]]] = []
    cur_group: List[List[ZS]] = [clusters[0]]
    cur_dir = 0
    for prev_cl, cur_cl in zip(clusters, clusters[1:]):
        d = _direction(prev_cl, cur_cl)
        if d == 0:
            groups.append(cur_group)
            cur_group = [cur_cl]
            cur_dir = 0
        elif cur_dir == 0:
            cur_group.append(cur_cl)
            cur_dir = d
        elif d == cur_dir:
            cur_group.append(cur_cl)
        else:
            groups.append(cur_group)
            cur_group = [cur_cl]
            cur_dir = d
    groups.append(cur_group)

    # 3) 生成 Trend
    trends: List[Trend] = []
    for group in groups:
        flat = [zs for cluster in group for zs in cluster]
        if len(group) == 1:
            kind = "盘整"
        else:
            d = _direction(group[0], group[-1])
            kind = "上涨" if d > 0 else "下跌" if d < 0 else "盘整"
        trends.append(
            Trend(
                kind=kind,
                zs_list=flat,
                sdt=flat[0].sdt,
                edt=flat[-1].edt,
                level=max(z.level for z in flat),
            )
        )
    return trends
