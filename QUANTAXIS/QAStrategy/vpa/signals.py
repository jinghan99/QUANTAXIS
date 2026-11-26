"""VPA 量价扫描 → 信号消息（``QAStrategy/vpa`` 职责内的转换）。

只读：扫描结果来自 ``vpa_daily_scans``（由每日 VPA 扫描写入），本模块不重算、
不补造。数据日与投递日分开：扫描最新数据日落后于最后交易日时，来源回执明确
标注 ``stale``，消息里的 ``as_of`` 仍是扫描自己的数据日。
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

__all__ = ["build_messages", "SIGNAL_LABELS"]

SIGNAL_LABELS = {"vpa_bullish": "量价偏多", "vpa_bearish": "量价偏空", "vpa_event": "数据日量价事件"}
_DIRECTIONS = {"bullish": "看多", "bearish": "看空", "neutral": "中性"}


def _event_kinds(scan: Mapping[str, Any], as_of: str) -> Dict[str, List[dict]]:
    grouped: Dict[str, List[dict]] = {"bullish": [], "bearish": []}
    for event in scan.get("latest_events") or []:
        if not isinstance(event, Mapping):
            continue
        direction = str(event.get("direction") or "")
        if direction not in grouped:
            continue
        if str(event.get("observed_on") or "") != as_of:
            continue
        grouped[direction].append(dict(event))
    return grouped


def build_messages(scan: Mapping[str, Any], *, name: str, scope: str) -> List[Any]:
    """单只证券的扫描文档 → 0~3 条消息（偏多/偏空判定 + 数据日事件）。"""
    from ..signals.contracts import SignalMessage

    security_id = str(scan.get("security_id") or "")
    as_of = str(scan.get("as_of_date") or "")
    if not security_id or not as_of:
        return []
    if str(scan.get("status") or "") not in ("completed", "partial"):
        return []
    bias = str(scan.get("bias") or "")
    alerts = scan.get("alerts") or {}
    attention = scan.get("attention_score")
    close = scan.get("last_close")
    held = scope == "position"
    messages: List[Any] = []

    if bias in ("bullish", "bearish"):
        direction = bias
        messages.append(SignalMessage(
            channel="vpa",
            signal_type=f"vpa_{bias}",
            scope=scope,
            security_id=security_id,
            name=name,
            as_of=as_of,
            observed_on=as_of,
            confirmed_on=as_of,
            severity="warning" if bias == "bearish" else "info",
            direction=direction,
            title=f"VPA {SIGNAL_LABELS[f'vpa_{bias}']}",
            summary=(f"{as_of} 日线量价扫描判定{_DIRECTIONS[direction]}，"
                     f"关注度 {attention if attention is not None else '—'}，"
                     f"警示 {alerts.get('warning', 0)} / 重要 {alerts.get('critical', 0)}，"
                     f"收盘 {close if close is not None else '—'}"
                     + ("；该证券在持仓中，仅作量价提示。" if held else "；研究用途，不构成交易指令。")),
            metrics={
                "attention_score": attention,
                "alerts": dict(alerts) if isinstance(alerts, Mapping) else {},
                "event_count": scan.get("event_count"),
                "last_close": close,
                "evidence_strength": scan.get("evidence_strength"),
                "coverage": scan.get("coverage"),
                "probability": scan.get("probability"),
            },
            link=f"/strategies/vpa?security={security_id}",
            source={"channel": "vpa", "run_id": scan.get("run_id"), "timeframe": "day"},
        ))

    grouped = _event_kinds(scan, as_of)
    for direction, events in grouped.items():
        if not events:
            continue
        kinds = [str(event.get("kind") or "") for event in events if event.get("kind")]
        if not kinds:
            continue
        messages.append(SignalMessage(
            channel="vpa",
            signal_type="vpa_event",
            scope=scope,
            security_id=security_id,
            name=name,
            as_of=as_of,
            observed_on=as_of,
            confirmed_on=None,
            severity="warning" if direction == "bearish" else "info",
            direction=direction,
            title=f"VPA 数据日{_DIRECTIONS[direction]}量价事件",
            summary=(f"{as_of} 观察到 {len(kinds)} 个{_DIRECTIONS[direction]}量价事件，"
                     f"关注度 {attention if attention is not None else '—'}，"
                     f"收盘 {close if close is not None else '—'}。"),
            metrics={
                "event_kinds": kinds,
                "attention_score": attention,
                "alerts": dict(alerts) if isinstance(alerts, Mapping) else {},
                "last_close": close,
                "evidence_strength": scan.get("evidence_strength"),
                "coverage": scan.get("coverage"),
            },
            link=f"/strategies/vpa?security={security_id}",
            source={"channel": "vpa", "run_id": scan.get("run_id"), "timeframe": "day"},
        ))
    return messages


def top_scans(scans: Sequence[Mapping[str, Any]], limit: int) -> List[Mapping[str, Any]]:
    """按关注度取前 N 条（用于 ``other`` 范围的截断，显式记录在回执）。"""
    ordered = sorted(scans, key=lambda row: (-float(row.get("attention_score") or 0),
                                             str(row.get("security_id") or "")))
    return ordered[:max(1, int(limit))]
