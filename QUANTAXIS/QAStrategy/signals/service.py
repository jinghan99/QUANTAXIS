"""信号投递编排：收集各来源消息 → 按设置过滤 → 幂等写入消息中心。

职责边界（AGENTS.md §4.1）：本模块只做编排与过滤，不直接读写 MongoDB
（通过 ``QAFetch.signals.inputs`` 读取、``QASU.signals.repository`` 写入），
每个策略的消息转换在 ``QAStrategy/<strategy>/signals.py``。

投递语义
--------
- 一次 ``deliver`` = 一个回执 + 若干条幂等消息；``message_id`` 稳定，
  重复投递只更新内容，不清空已读状态；
- 来源状态（available/partial/degraded/unavailable/disabled）逐项写入回执，
  部分来源失败不会阻止其他来源投递，也不会伪装成完整成功。
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from uuid import uuid4

from .contracts import (CATALOG, RULE_VERSION, SCOPES, SEVERITY_ORDER,
                        SignalMessage, validate_settings)
from .risk import build_messages as build_risk_messages

__all__ = ["SignalDeliveryService", "SignalUnavailable", "SOURCE_LABELS", "MAX_OTHER_VPA"]

LOGGER = logging.getLogger("quantaxis.signals")
SOURCE_LABELS = {"chan": "缠论", "vpa": "VPA", "risk": "止损止盈", "funnel": "漏斗"}
MAX_OTHER_VPA = 50


class SignalUnavailable(RuntimeError):
    """数据日或输入不可用（HTTP 503）。"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SignalDeliveryService:
    RULE_VERSION = RULE_VERSION

    def __init__(self, inputs: Any, repository: Any, *, environment: str = "dev",
                 chan_analyzer: Any = None, clock=None, logger: Any = None) -> None:
        self.inputs = inputs
        self.repository = repository
        self.environment = environment
        self.chan_analyzer = chan_analyzer
        self.clock = clock or _utc_now
        self.logger = logger or LOGGER

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _resolve_scopes(settings: Mapping[str, Any],
                        explicit: Optional[Sequence[str]]) -> List[str]:
        if explicit:
            unknown = [item for item in explicit if item not in SCOPES]
            if unknown:
                raise ValueError(f"未知投递范围：{', '.join(unknown)}")
            return [scope for scope in SCOPES if scope in set(explicit)]
        selected = [scope for scope in SCOPES if settings["scopes"].get(scope)]
        if not selected:
            raise ValueError("至少需要开启一个投递范围（持仓/自选/其他）")
        return selected

    @staticmethod
    def _scope_map(positions: Mapping[str, Any],
                   watchlist: Mapping[str, str]) -> Dict[str, str]:
        mapping: Dict[str, str] = {security_id: "position" for security_id in positions}
        for security_id in watchlist:
            mapping.setdefault(security_id, "watchlist")
        return mapping

    def _resolve_settings(self, settings: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
        if settings is None:
            return self.repository.settings()
        return validate_settings(settings)

    # ------------------------------------------------------------------ collect
    def collect(self, *, settings: Optional[Mapping[str, Any]] = None,
                scopes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """收集并过滤消息（不写库）。返回消息与逐来源回执。"""
        effective = self._resolve_settings(settings)
        selected_scopes = self._resolve_scopes(effective, scopes)

        as_of = self.inputs.latest_trade_date()
        if not as_of:
            raise SignalUnavailable("stock_day 没有可用交易日，无法生成信号消息")
        positions, position_notes = self.inputs.positions()
        watchlist = self.inputs.watchlist()
        scope_of = self._scope_map(positions, watchlist)

        raw: List[SignalMessage] = []
        sources: List[Dict[str, Any]] = []

        for channel in ("chan", "vpa", "risk", "funnel"):
            config = effective["channels"][channel]
            if not config["enabled"]:
                sources.append(self._source(channel, "disabled", None, 0, 0,
                                            ["该来源已在信号管理中关闭"]))
                continue
            collector = getattr(self, f"_collect_{channel}")
            try:
                messages, report = collector(
                    config, positions, watchlist, scope_of, selected_scopes, as_of)
            except Exception as exc:  # noqa: BLE001 - 单来源失败不阻塞其他来源
                self.logger.exception("Signal source %s failed", channel)
                sources.append(self._source(
                    channel, "failed", as_of, 0, 0,
                    [f"{type(exc).__name__}: {exc}"]))
                continue
            raw.extend(messages)
            sources.append(report)

        delivered: Dict[str, SignalMessage] = {}
        filtered = 0
        minimum = SEVERITY_ORDER[effective["severity_min"]]
        for message in raw:
            config = effective["channels"][message.channel]
            if not config["types"].get(message.signal_type, False):
                filtered += 1
                continue
            if SEVERITY_ORDER[message.severity] < minimum:
                filtered += 1
                continue
            if message.scope not in selected_scopes:
                filtered += 1
                continue
            delivered[message.key(self.environment)] = message

        by_channel = {channel: 0 for channel in CATALOG}
        for message in delivered.values():
            by_channel[message.channel] += 1

        return {
            "status": "available",
            "as_of": as_of,
            "environment": self.environment,
            "scopes": selected_scopes,
            "messages": list(delivered.values()),
            "sources": sources,
            "counts": {
                "collected": len(raw),
                "delivered": len(delivered),
                "filtered": filtered,
                "by_channel": by_channel,
            },
            "notes": position_notes,
            "settings_hash": self._hash(effective),
        }

    # ------------------------------------------------------------------ channels
    def _collect_chan(self, config, positions, watchlist, scope_of, scopes, as_of):
        params = config["params"]
        notes: List[str] = []
        ids: List[str] = []
        if "position" in scopes:
            ids.extend(positions)
        if "watchlist" in scopes:
            ids.extend(sid for sid in watchlist if sid not in positions)
        if "other" in scopes:
            notes.append("缠论「其他」范围不做全市场逐只重算；全市场信号榜仍在缠论结构页按需计算")
        messages: List[SignalMessage] = []
        if not ids:
            return messages, self._source("chan", "skipped", None, 0, 0,
                                          ["持仓/自选范围内没有证券"])
        if self.chan_analyzer is None:
            return messages, self._source("chan", "unavailable", as_of, 0, 0,
                                          ["缠论计算器未装配"])
        analysis = self.chan_analyzer.analyze(
            sorted(set(ids)), as_of=as_of, basis=str(params.get("basis") or "bi"),
            lookback_bars=int(params.get("lookback_bars") or 10),
            pending_bars=int(params.get("pending_bars") or 5))
        from ..chan.signals import build_messages as build_chan_messages

        available = 0
        for security_id in sorted(set(ids)):
            item = (analysis.get("items") or {}).get(security_id)
            if not item:
                continue
            if item.get("status") != "available":
                continue
            available += 1
            name = str((positions.get(security_id) or {}).get("name")
                       or watchlist.get(security_id) or "")
            messages.extend(build_chan_messages(
                security_id, item, name=name,
                scope=scope_of.get(security_id, "other"), as_of=as_of,
                basis=str(params.get("basis") or "bi")))
        status = analysis.get("status")
        if not available:
            status = "unavailable"
        elif status == "available" and available < len(set(ids)):
            status = "partial"
        notes = list(analysis.get("notes") or []) + notes
        if analysis.get("as_of") and analysis["as_of"] != as_of:
            status = "degraded"
            notes.append(f"结构数据日 {analysis['as_of']} 与最后交易日 {as_of} 不一致")
        return messages, self._source("chan", status, analysis.get("as_of"),
                                      len(set(ids)), len(messages), notes)

    def _collect_vpa(self, config, positions, watchlist, scope_of, scopes, as_of):
        notes: List[str] = []
        messages: List[SignalMessage] = []
        ids = []
        if "position" in scopes:
            ids.extend(positions)
        if "watchlist" in scopes:
            ids.extend(sid for sid in watchlist if sid not in positions)
        scan_as_of = None
        if ids:
            payload = self.inputs.vpa_scans_for(sorted(set(ids)))
            scan_as_of = payload.get("as_of")
            notes.extend(payload.get("notes") or [])
            for scan in payload.get("scans") or []:
                security_id = str(scan.get("security_id") or "")
                name = str(scan.get("name")
                           or (positions.get(security_id) or {}).get("name")
                           or watchlist.get(security_id) or "")
                messages.extend(self._vpa_messages(scan, name=name,
                                                   scope=scope_of.get(security_id, "other")))
        if "other" in scopes:
            extra = self.inputs.vpa_directional(MAX_OTHER_VPA)
            scan_as_of = scan_as_of or extra.get("as_of")
            notes.extend(extra.get("notes") or [])
            known = {message.security_id for message in messages}
            for scan in extra.get("scans") or []:
                security_id = str(scan.get("security_id") or "")
                if security_id in known:
                    continue
                messages.extend(self._vpa_messages(
                    scan, name=str(scan.get("name") or ""), scope="other"))
        if not messages:
            status = "unavailable" if not ids and "other" not in scopes else "skipped"
            if scan_as_of:
                notes.append(f"VPA 最新数据日 {scan_as_of} 没有可投递的方向性信号")
            return messages, self._source("vpa", status, scan_as_of, len(set(ids)),
                                          len(messages), notes)
        status = "available"
        if scan_as_of and scan_as_of != as_of:
            status = "degraded"
            notes.append(f"VPA 最新数据日 {scan_as_of} 落后于最后交易日 {as_of}，消息按扫描数据日标注")
        return messages, self._source("vpa", status, scan_as_of, len(set(ids)),
                                      len(messages), notes)

    def _collect_funnel(self, config, positions, watchlist, scope_of, scopes, as_of):
        params = config["params"]
        run = self.inputs.funnel_latest(int(params.get("max_candidates") or 200))
        if not run:
            return [], self._source("funnel", "unavailable", None, 0, 0,
                                    ["没有已完成的漏斗扫描"])
        from ..funnel.signals import build_messages as build_funnel_messages

        messages: List[SignalMessage] = []
        counts = run.get("counts") or {}
        considered = 0
        for candidate in run.get("candidates") or []:
            security_id = str(candidate.get("security_id") or "")
            scope = scope_of.get(security_id, "other")
            if scope not in scopes:
                continue
            considered += 1
            messages.extend(build_funnel_messages(candidate, scope=scope, run=run))
        run_as_of = str((run.get("parameters") or {}).get("as_of_date") or "")
        notes = [f"扫描批次 {run.get('run_id')}（{run.get('status')}），"
                 f"买入 {counts.get('buy', 0)} / 观察 {counts.get('watch', 0)}"]
        status = "available" if run.get("status") == "completed" else "partial"
        if run_as_of and run_as_of != as_of:
            notes.append(f"扫描数据日 {run_as_of} 落后于最后交易日 {as_of}")
        return messages, self._source("funnel", status, run_as_of or None,
                                      considered, len(messages), notes)

    def _collect_risk(self, config, positions, watchlist, scope_of, scopes, as_of):
        if "position" not in scopes or not positions:
            return [], self._source("risk", "skipped", as_of, 0, 0,
                                    ["没有持仓证券"])
        closes = self.inputs.last_closes(sorted(positions), as_of)
        messages: List[SignalMessage] = []
        notes: List[str] = []
        checked = 0
        for security_id in sorted(positions):
            close = closes.get(security_id)
            if not close:
                notes.append(f"{security_id} 在 {as_of} 前没有收盘价，跳过止损止盈检查")
                continue
            checked += 1
            messages.extend(build_risk_messages(
                positions[security_id], as_of=as_of, close=close["close"],
                close_date=close.get("date"), settings=config))
        status = "available" if checked else "unavailable"
        if checked and checked < len(positions):
            status = "partial"
        if not messages:
            notes.append(f"已检查 {checked} 个持仓，未触发止损/止盈")
        return messages, self._source("risk", status, as_of, checked, len(messages), notes)

    # ------------------------------------------------------------------ vpa helper
    @staticmethod
    def _vpa_messages(scan: Mapping[str, Any], *, name: str, scope: str):
        from ..vpa.signals import build_messages as build_vpa_messages

        return build_vpa_messages(scan, name=name, scope=scope)

    # ------------------------------------------------------------------ deliver
    def deliver(self, *, trigger: str = "manual", scopes: Optional[Sequence[str]] = None,
                dry_run: bool = False) -> Dict[str, Any]:
        if trigger not in ("manual", "schedule"):
            raise ValueError("trigger 可选：manual/schedule")
        started = self.clock()
        result = self.collect(scopes=scopes)
        documents = [message.to_document(self.environment) for message in result["messages"]]
        counts = dict(result["counts"])
        if dry_run:
            counts.update({"inserted": 0, "updated": 0, "dry_run": True})
        else:
            receipt = self.repository.upsert_messages(documents, delivered_at=started.isoformat())
            counts.update({"inserted": receipt.get("inserted", 0),
                           "updated": receipt.get("updated", 0), "dry_run": False})
        finished = self.clock()
        status = self._delivery_status(result["sources"])
        payload = {
            "delivery_id": f"{self.environment}-{trigger}-{uuid4().hex[:12]}",
            "environment": self.environment,
            "trigger": trigger,
            "status": status,
            "as_of": result["as_of"],
            "scopes": result["scopes"],
            "counts": counts,
            "sources": result["sources"],
            "notes": result["notes"],
            "settings_hash": result["settings_hash"],
            "rule_version": self.RULE_VERSION,
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "duration_ms": int((finished - started).total_seconds() * 1000),
            "dry_run": bool(dry_run),
        }
        if not dry_run:
            self.repository.record_delivery(payload)
        else:
            payload["items"] = documents[:20]
        self.logger.info(
            "Signal delivery %s trigger=%s status=%s as_of=%s collected=%s delivered=%s",
            payload["delivery_id"], trigger, status, payload["as_of"],
            counts.get("collected"), counts.get("delivered"))
        return payload

    @staticmethod
    def _delivery_status(sources: Sequence[Mapping[str, Any]]) -> str:
        active = [str(source.get("status")) for source in sources
                  if source.get("status") not in ("disabled",)]
        if not active:
            return "skipped"
        if all(status in ("unavailable", "failed") for status in active):
            return "failed"
        if any(status in ("partial", "degraded", "unavailable", "failed") for status in active):
            return "partial"
        return "completed"

    @staticmethod
    def _source(channel: str, status: str, as_of: Optional[str], scanned: int,
                messages: int, notes: Sequence[str]) -> Dict[str, Any]:
        return {
            "source": channel,
            "label": SOURCE_LABELS[channel],
            "status": status,
            "as_of": as_of,
            "scanned": int(scanned),
            "messages": int(messages),
            "notes": [str(note) for note in notes][:12],
        }

    @staticmethod
    def _hash(settings: Mapping[str, Any]) -> str:
        payload = json.dumps({key: settings.get(key) for key in
                              ("channels", "scopes", "severity_min")},
                             ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
