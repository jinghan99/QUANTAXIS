"""漏斗扫描候选 → 信号消息（``QAStrategy/funnel`` 职责内的转换）。

只读：读取最近一次已完成（completed/partial）扫描的候选，不重跑扫描、不改候选。
信号以候选自身的 ``signal`` 为准；``skip`` 候选不出消息。
"""
from __future__ import annotations

from typing import Any, List, Mapping

__all__ = ["build_messages"]

SIGNAL_LABELS = {"funnel_buy": "漏斗买入候选", "funnel_watch": "漏斗观察候选"}


def build_messages(candidate: Mapping[str, Any], *, scope: str, run: Mapping[str, Any]) -> List[Any]:
    from ..signals.contracts import SignalMessage

    security_id = str(candidate.get("security_id") or "")
    signal = str(candidate.get("signal") or "")
    if not security_id or signal not in ("buy", "watch"):
        return []
    as_of = str((run.get("parameters") or {}).get("as_of_date") or "")
    run_id = str(run.get("run_id") or candidate.get("run_id") or "")
    if not as_of:
        return []
    scores = candidate.get("scores") or {}
    reasons = [str(item) for item in (candidate.get("reasons") or []) if item][:3]
    signal_type = f"funnel_{signal}"
    label = SIGNAL_LABELS[signal_type]
    messages: List[Any] = []
    messages.append(SignalMessage(
        channel="funnel",
        signal_type=signal_type,
        scope=scope,
        security_id=security_id,
        name=str(candidate.get("name") or ""),
        as_of=as_of,
        observed_on=as_of,
        confirmed_on=as_of,
        severity="info",
        direction="bullish" if signal == "buy" else "neutral",
        title=label,
        summary=(f"{as_of} 漏斗扫描（{run.get('status')}）判定{label}，"
                 f"综合得分 {scores.get('total', '—')}，最终排名 {scores.get('final_rank', '—')}，"
                 f"概率 {scores.get('probability', '—')}"
                 + (f"；{reasons[0]}" if reasons else "")
                 + "；研究候选，不是推荐。"),
        metrics={
            "scores": dict(scores) if isinstance(scores, Mapping) else {},
            "sector": candidate.get("sector"),
            "profile_type": candidate.get("profile_type"),
            "production_eligible": bool(candidate.get("production_eligible")),
            "capacity_pass": bool(candidate.get("capacity_pass")),
            "reasons": reasons,
        },
        link=f"/strategies/funnel/stocks/{security_id}?run={run_id}",
        source={"channel": "funnel", "run_id": run_id, "run_status": run.get("status")},
    ))
    return messages
