"""ChanVPA 行情读取：复用 VPA 的严格证据入口，不做结构/评分。

职责边界（``AGENTS.md`` 第 4.1 节）：只负责**读取与就绪证据**，
不做复权变换、不做结构计算、不做评分、不写数据库。

为什么复用 ``MongoVPAInputs``
----------------------------
VPA 的输入契约已经覆盖 ChanVPA 所需的全部硬证据：RAW/QFQ 逐日对齐、
交易日历全覆盖、证券身份、单位声明、除权版本、来源可得时间、快照选择。
缠论自己的 ``DailyBarLoader`` 允许原始价且不校验日历覆盖，直接复用它
会绕过这些校验。因此这里只做一层薄封装，把 ``loaded`` 结果整理成
不可变的 :class:`ChanVpaInput`，其余校验仍由 ``prepare_bars`` 负责。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from QUANTAXIS.QAData.vpa import contracts as market_contracts
from QUANTAXIS.QAFetch.trading_calendar import MongoTradingCalendar
from QUANTAXIS.QAFetch.vpa.inputs import MongoVPAInputs

__all__ = ["ChanVpaInput", "ChanVpaInputSource"]


@dataclass(frozen=True)
class ChanVpaInput:
    """一次只读取数的产物；``stock`` 仍由 ``prepare_bars`` 校验。"""

    security_id: str
    name: str | None
    stock: Any
    calendar: dict[str, Any]
    meta: dict[str, Any]


def _meta_of(loaded: dict[str, Any]) -> dict[str, Any]:
    """只保留可追溯字段，避免把整包原始结果带进策略层。"""
    keys = (
        "snapshot_id",
        "snapshot_kind",
        "effective_start",
        "effective_end",
        "coverage",
        "coverage_verified",
        "missing_raw",
        "unexpected_dates",
        "volume_comparability_events",
        "stored_anchor",
        "available_at",
        "latest_raw",
        "security_source",
        "raw_content_hash",
        "stored_raw_version",
        "snapshot_coverage",
        "requested_start",
        "requested_end",
    )
    return {key: loaded.get(key) for key in keys}


class ChanVpaInputSource:
    """只读输入源；不创建客户端以外的任何资源。"""

    def __init__(
        self,
        database: Any,
        *,
        maximum_bars: int = 2000,
        calendar: MongoTradingCalendar | None = None,
    ) -> None:
        self._inputs = MongoVPAInputs(
            database,
            market_contracts,
            maximum_bars=maximum_bars,
            calendar=calendar or MongoTradingCalendar(database),
        )

    def load(
        self,
        security_id: str,
        start_date: str,
        end_date: str,
        snapshot_id: str | None = None,
    ) -> ChanVpaInput:
        """读取并返回带证据的输入；任何证据缺口都由底层抛错，不在此降级。"""
        loaded = self._inputs.load(security_id, start_date, end_date, snapshot_id)
        return ChanVpaInput(
            security_id=security_id,
            name=loaded.get("security_name"),
            stock=loaded["stock"],
            calendar=loaded["calendar"],
            meta=_meta_of(loaded),
        )
