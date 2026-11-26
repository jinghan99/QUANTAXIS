"""信号榜排序规则（策略层）。

职责：给定已分析的结构结果，挑出「最近 ``window`` 根 bar 内被确认」的买点。

排序口径（2026-11-11 用户要求）：**最近确认的买点优先**，
即 ``dt_confirm`` 越接近最新交易日越靠前；同一天再按强度、代码排序。
数据读取归 ``QAFetch``、HTTP 归 ``QAWebServer``，本模块只做筛选与排序规则。

口径
----
- 只认 ``dt_confirm``（突破确认时间），不认 ``dt``，避免把未确认信号当热点；
- ``dt_confirm`` 必须落在标的最后 ``window`` 根已完成 bar 之内；
- 只取买点（B1/B2/B3），卖点不是"关注理由"；
- **先按确认时间倒序**，再按强度倒序，最后按代码稳定排序，保证结果可复现。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from ...QAIndicator.chan.engine import ChanResult

__all__ = ["BUY_TYPES", "STAGE_ORDER", "recent_signals", "rank_signals"]

BUY_TYPES = ("B1", "B2", "B3")

#: ``trend_stage`` 的排序优先级（仅当 ``prefer_stage=True`` 时生效）
STAGE_ORDER = {
    "startup": 0,
    "pullback": 1,
    "main_up": 2,
    "divergence": 3,
    "unclear": 4,
}


def _stage_of(signal) -> str:
    obs = (getattr(signal, "evidence", {}) or {}).get("obs") or {}
    stage = (obs.get("trend_stage") or {}).get("stage")
    return stage if stage in STAGE_ORDER else ""


def recent_signals(result: ChanResult, window: int) -> List[dict]:
    """返回某标最近 ``window`` 根 bar 内确认的买点（按确认时间升序）。"""
    bars = result.bars_raw
    if not bars:
        return []
    cutoff = bars[max(0, len(bars) - window)].dt
    out: List[dict] = []
    for sig in result.signals:
        if sig.type not in BUY_TYPES or sig.dt_confirm is None:
            continue
        if getattr(sig, "status", None) in ("invalidated", "expired"):
            continue
        if sig.dt_confirm < cutoff:
            continue
        out.append(
            {
                "security_id": result.symbol,
                "signal_type": sig.type,
                "direction": sig.direction,
                "dt": sig.dt.isoformat(sep=" "),
                "dt_confirm": sig.dt_confirm.isoformat(sep=" "),
                "price_trigger": round(sig.price_trigger, 4),
                "price_invalidate": round(sig.price_invalidate, 4),
                "strength": round(sig.strength, 4),
                "grade": sig.grade,
                "uid": sig.uid,
                # 观测字段：仅展示与可选排序，不参与信号判定（C-8.15）
                "trend_stage": _stage_of(sig),
                "last_close": round(bars[-1].close, 4),
                "last_dt": bars[-1].dt.isoformat(sep=" "),
                "bars": len(bars),
                "state": result.state,
            }
        )
    return out


def rank_signals(
    results: Dict[str, ChanResult],
    window: int = 10,
    limit: int = 50,
    prefer_stage: bool = False,
) -> List[dict]:
    """跨标的汇总并排序（每标的只保留最近一个买点）。

    ``prefer_stage=True`` 时，在**同一确认日**内按 ``trend_stage``
    （启动 → 回抽 → 主升 → 背驰段 → 不明确）优先；确认日仍是第一排序键，
    不改变既有“最近确认优先”的口径。
    """
    rows: List[dict] = []
    for result in results.values():
        items = recent_signals(result, window)
        if items:
            rows.append(items[-1])

    def sort_key(r: dict):
        head = -datetime.fromisoformat(r["dt_confirm"]).timestamp()
        if not prefer_stage:
            return (head, -r["strength"], r["security_id"])
        stage_rank = STAGE_ORDER.get(r.get("trend_stage") or "", len(STAGE_ORDER))
        return (head, stage_rank, -r["strength"], r["security_id"])

    rows.sort(key=sort_key)
    return rows[:limit]
