"""B2 策略洞察四区块：今日提醒、事件明细、单股资金回测、后续涨跌概率。

职责边界（``AGENTS.md`` 第 4.1 节）：只做**只读汇总与适配**。事件来自
``ChanVpaAnalysis.signals``，回测与概率直接复用 ``QAStrategy/chan/insight``
的实现（同一撮合/统计口径），不再写第二套。不写库、不下单、不接 HTTP。

口径
----
- 所有日期与价格只来自 ``as_of`` 及以前的数据；
- 无事件、无样本、无可执行信号时显式返回 ``unavailable`` / ``insufficient_samples``，
  不补 0%、不编造提醒；
- 概率是**样本内描述性频率**，未做样本外验证。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace
from typing import Any, Optional, Sequence

from QUANTAXIS.QAStrategy.chan.insight import (
    HORIZONS,
    MIN_CONDITION_SAMPLES,
    horizon_probabilities,
    single_stock_backtest,
)

from .strategy import ChanVpaAnalysis
from .vpa_labels import select_vpa_events

__all__ = [
    "build_alerts",
    "build_backtest",
    "build_events",
    "build_insight",
    "build_vpa_events",
    "build_probabilities",
    "build_recommendation",
]

_SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
_INVALIDATION_LOOKBACK_BARS = 10
_PENDING_LOOKBACK_BARS = 5
_STATUS_LABELS = {"confirmed": "已确认", "invalidated": "已失效", "pending": "待确认"}


def _date_of(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


def _benchmark(bars: Sequence[Any]) -> dict[str, Any]:
    """同期买入持有基准（无 B2 时用于回测卡片的参照，不是策略收益）。"""
    if len(bars) < 2:
        return {"status": "unavailable"}
    closes = [float(bar.close) for bar in bars]
    peak, drawdown = closes[0], 0.0
    for close in closes:
        peak = max(peak, close)
        if peak > 0:
            drawdown = max(drawdown, (peak - close) / peak)
    return {
        "status": "available",
        "total_return": round(closes[-1] / closes[0] - 1, 6),
        "max_drawdown": round(drawdown, 6),
        "bars": len(bars),
    }


def build_vpa_events(analysis: ChanVpaAnalysis, *, limit: int = 10) -> dict[str, Any]:
    """最近的量价事件；B2 为空时用它填充“事件明细”。"""
    rows, _ = select_vpa_events(analysis.observations, limit=100000)
    return {
        "as_of": analysis.as_of_date.isoformat(),
        "total": len(rows),
        "truncated": len(rows) > limit,
        "items": rows[:limit],
    }


def _proxy(analysis: ChanVpaAnalysis, signals: Sequence[Any]) -> Any:
    return SimpleNamespace(
        signals=list(signals),
        bars_raw=list(analysis.bars),
        symbol=analysis.security_id.replace(":", ""),
    )


def _signal_by_uid(analysis: ChanVpaAnalysis) -> dict[str, Any]:
    return {
        str(getattr(signal, "uid", "")): signal
        for signal in (analysis.chan_result.signals if analysis.chan_result else [])
    }


def build_events(analysis: ChanVpaAnalysis) -> dict[str, Any]:
    """把已确认 B2 转成事件；失效按分析日收盘价判定。"""
    last_close = analysis.meta.get("last_close")
    items = []
    for signal in analysis.signals:
        stop = signal.get("stop_price")
        invalidated = (
            last_close is not None and stop is not None and float(last_close) < float(stop)
        )
        status = "invalidated" if invalidated else "confirmed"
        confirmed_on = signal["structure_state"]["confirmed_on"]
        items.append({
            "event_id": f"{analysis.security_id}:{confirmed_on}:B2:"
                        f"{signal['structure_state'].get('signal_uid')}",
            "kind": "B2",
            "direction": "bullish",
            "observed_on": signal["structure_state"]["observed_on"],
            "confirmed_on": confirmed_on,
            "status": status,
            "status_label": _STATUS_LABELS[status],
            "price_trigger": signal.get("entry_reference"),
            "price_invalidate": stop,
            "score": signal.get("score_total"),
            "grade": signal.get("grade"),
            "executable": bool(signal.get("executable")),
            "reason": "；".join(signal.get("hard_gate", {}).get("reasons") or []) or None,
        })
    items.sort(key=lambda item: (item["confirmed_on"] or "", item["event_id"]), reverse=True)
    return {
        "as_of": analysis.as_of_date.isoformat(),
        "items": items,
        "counts": {
            "total": len(items),
            "confirmed": sum(1 for item in items if item["status"] == "confirmed"),
            "invalidated": sum(1 for item in items if item["status"] == "invalidated"),
        },
    }


def _pending_signals(analysis: ChanVpaAnalysis) -> list[Any]:
    """最近若干根内出现、但尚未被后续 K 线确认的 B2（只读）。"""
    if analysis.chan_result is None or analysis.features is None:
        return []
    days = list(analysis.features["date"])
    if not days:
        return []
    as_of_index = len(days) - 1
    pending = []
    for signal in analysis.chan_result.signals:
        if getattr(signal, "type", "") != "B2" or getattr(signal, "direction", 0) <= 0:
            continue
        if getattr(signal, "dt_confirm", None) is not None:
            continue
        day = signal.dt.date()
        if day not in days:
            continue
        if as_of_index - days.index(day) <= _PENDING_LOOKBACK_BARS:
            pending.append(signal)
    return pending


def build_alerts(
    analysis: ChanVpaAnalysis,
    events: dict[str, Any],
    *,
    latest_complete_date: Optional[date] = None,
) -> dict[str, Any]:
    """今日事件提醒：数据日新确认、不可执行原因、失效与待确认。"""
    as_of_text = analysis.as_of_date.isoformat()
    items: list[dict[str, Any]] = []

    for event in events["items"]:
        if event["confirmed_on"] != as_of_text:
            continue
        if event["executable"]:
            items.append({
                "alert_id": f"confirm:{event['event_id']}",
                "kind": "b2_confirmed",
                "severity": "info",
                "direction": "bullish",
                "observed_on": event["observed_on"],
                "message": f"今日确认 B2，评分 {event['score']}（{event['grade']}），"
                           f"参考买入 {event['price_trigger']}，结构止损 {event['price_invalidate']}",
                "action": "研究信号，不构成交易指令",
                "event_id": event["event_id"],
            })
        else:
            items.append({
                "alert_id": f"observe:{event['event_id']}",
                "kind": "b2_not_executable",
                "severity": "warning",
                "direction": "bullish",
                "observed_on": event["observed_on"],
                "message": f"今日确认 B2，但未通过执行门槛：{event['reason'] or '原因未记录'}",
                "action": "只观察，不建仓",
                "event_id": event["event_id"],
            })

    days = list(analysis.features["date"]) if analysis.features is not None else []
    recent_days = {
        day.isoformat()
        for day in days[max(0, len(days) - _INVALIDATION_LOOKBACK_BARS):]
    }
    for event in events["items"]:
        if event["status"] == "invalidated" and event["confirmed_on"] in recent_days:
            items.append({
                "alert_id": f"invalid:{event['event_id']}",
                "kind": "b2_invalidated",
                "severity": "critical",
                "direction": "bearish",
                "observed_on": event["confirmed_on"],
                "message": f"B2 结构已跌破止损 {event['price_invalidate']}，按失效处理",
                "action": "若持仓，核对失效价与仓位约束",
                "event_id": event["event_id"],
            })

    for signal in _pending_signals(analysis):
        items.append({
            "alert_id": f"pending:{getattr(signal, 'uid', '')}",
            "kind": "b2_pending",
            "severity": "warning",
            "direction": "bullish",
            "observed_on": signal.dt.date().isoformat(),
            "message": "B2 结构待确认（尚未被后续 K 线突破确认）",
            "action": "等待确认，不提前交易",
            "event_id": None,
        })
    items.sort(key=lambda item: (_SEVERITY_ORDER[item["severity"]], item["observed_on"] or ""))
    counts = {key: sum(1 for item in items if item["severity"] == key)
              for key in ("critical", "warning", "info")}
    is_today = bool(latest_complete_date is not None
                    and latest_complete_date == analysis.as_of_date)
    summary = (
        f"{as_of_text}：严重 {counts['critical']}、警告 {counts['warning']}、提示 {counts['info']}"
        if items else f"{as_of_text}：无今日事件提醒"
    )
    notes = []
    if not is_today:
        notes.append("分析日不是最新完整交易日，提醒不代表“今日”")
    return {
        "as_of": as_of_text,
        "is_today": is_today,
        "items": items,
        "summary": summary,
        "notes": notes,
    }


def _run_backtest(analysis: ChanVpaAnalysis, selected: Sequence[Any], basis: str,
                  initial_cash: float) -> dict[str, Any]:
    proxy = _proxy(analysis, selected)
    result = single_stock_backtest(
        proxy, list(analysis.bars), analysis.security_id, initial_cash=initial_cash)
    result["basis"] = basis
    result["signal_count"] = len(selected)
    return result


def build_backtest(analysis: ChanVpaAnalysis, *, initial_cash: float = 100_000.0) -> dict[str, Any]:
    """单股资金回测：优先可执行 B2；没有时回退到结构口径并显式标注。"""
    benchmark = _benchmark(analysis.bars)
    if analysis.chan_result is None:
        return {
            "status": "unavailable",
            "reason": "缺少结构结果，无法回测",
            "metrics": None,
            "equity_curve": [],
            "trades": [],
            "config": {"initial_cash": initial_cash},
            "benchmark": benchmark,
        }
    by_uid = _signal_by_uid(analysis)
    executable_uids = {
        signal["structure_state"].get("signal_uid")
        for signal in analysis.signals
        if signal.get("executable")
    }
    executable_uids.discard(None)
    executable = [by_uid[uid] for uid in executable_uids if uid in by_uid]
    if executable:
        result = _run_backtest(analysis, executable, "executable", initial_cash)
        result["benchmark"] = benchmark
        return result

    structure = [
        signal for signal in analysis.chan_result.signals
        if getattr(signal, "type", "") == "B2"
        and getattr(signal, "direction", 0) > 0
        and getattr(signal, "dt_confirm", None) is not None
    ]
    if not structure:
        return {
            "status": "unavailable",
            "reason": "窗口内没有已确认 B2，无法回测",
            "metrics": None,
            "equity_curve": [],
            "trades": [],
            "config": {"initial_cash": initial_cash},
            "basis": "none",
            "signal_count": 0,
            "benchmark": benchmark,
        }
    result = _run_backtest(analysis, structure, "structure_only", initial_cash)
    result["note"] = "未加执行门槛（含未通过需求/RR 的 B2），仅作结构研究，不代表可执行策略"
    result["benchmark"] = benchmark
    return result


def build_probabilities(
    analysis: ChanVpaAnalysis,
    *,
    min_samples: int = MIN_CONDITION_SAMPLES,
) -> dict[str, Any]:
    """1/3/5/10/20 日后续涨跌概率（同类型 B2 条件频率，样本不足回退基准率）。"""
    if analysis.chan_result is None:
        return {
            "status": "unavailable",
            "as_of": analysis.as_of_date.isoformat(),
            "horizons": {},
            "method": "confirmed_b2_event_frequency",
            "validation_status": "in_sample_descriptive_not_oos",
            "notes": ["缺少结构结果，无法计算后续概率。"],
        }
    confirmed = [
        signal for signal in analysis.chan_result.signals
        if getattr(signal, "type", "") == "B2"
        and getattr(signal, "direction", 0) > 0
        and getattr(signal, "dt_confirm", None) is not None
    ]
    proxy = _proxy(analysis, confirmed)
    payload = horizon_probabilities(
        proxy, list(analysis.bars), horizons=HORIZONS, min_samples=min_samples)
    for item in payload.get("horizons", {}).values():
        base = item.get("base") or {}
        if item.get("degraded"):
            item["base_sample_size"] = base.get("sample_size")
        if item.get("up_probability") is None and base.get("up_probability") is not None:
            item["up_probability"] = base.get("up_probability")
            item["down_probability"] = base.get("down_probability")
            item["flat_probability"] = base.get("flat_probability")
            item["base_sample_size"] = base.get("sample_size")
            item["degraded"] = True
    payload["cohort"] = "confirmed_b2"
    payload["cohort_size"] = len(confirmed)
    payload["min_samples"] = int(min_samples)
    payload["validation_status"] = "in_sample_descriptive_not_oos"
    notes = list(payload.get("notes") or [])
    notes.append("样本内描述性频率，未做样本外验证；不是收益承诺。")
    insufficient = [key for key, item in payload.get("horizons", {}).items()
                    if item.get("status") == "insufficient_samples"]
    if insufficient:
        notes.append(
            f"条件样本不足（min_samples={int(min_samples)}），已降级为全样本基准率；"
            f"降级期限：{','.join(sorted(insufficient, key=int))}"
        )
    payload["notes"] = notes
    return payload


def build_recommendation(analysis: ChanVpaAnalysis,
                         probabilities: dict[str, Any]) -> dict[str, Any]:
    """当前时点的买卖概率摘要（描述性统计，不是交易指令）。"""
    horizons = probabilities.get("horizons") or {}
    chosen_key = next((key for key in ("5", "3", "10", "1", "20") if key in horizons), None)
    row = horizons.get(chosen_key) if chosen_key else None
    latest = analysis.signals[0] if analysis.signals else None
    if latest is None:
        state = "no_signal"
        label = "当前没有已确认 B2"
    elif latest.get("executable"):
        state = "executable"
        label = "B2 结构成立且通过执行门槛（研究信号）"
    else:
        state = "structure_only"
        label = "B2 结构成立，但未通过执行门槛"
    return {
        "as_of": analysis.as_of_date.isoformat(),
        "state": state,
        "label": label,
        "horizon": int(chosen_key) if chosen_key else None,
        "basis": (row or {}).get("basis"),
        "degraded": bool((row or {}).get("degraded")),
        "buy_probability": (row or {}).get("up_probability"),
        "sell_probability": (row or {}).get("down_probability"),
        "flat_probability": (row or {}).get("flat_probability"),
        "signal_confirmed_on": (latest or {}).get("structure_state", {}).get("confirmed_on"),
        "score": (latest or {}).get("score_total"),
        "grade": (latest or {}).get("grade"),
        "notes": [
            "概率为历史条件/基准频率，未做样本外验证，不构成买卖指令。",
            "条件样本不足时展示全样本基准率，并在 basis/degraded 中标注。",
        ],
    }


def build_insight(
    analysis: ChanVpaAnalysis,
    *,
    latest_complete_date: Optional[date] = None,
    initial_cash: float = 100_000.0,
) -> dict[str, Any]:
    """聚合四区块；任一块不可用都保留原因，不伪造成功。"""
    events = build_events(analysis)
    alerts = build_alerts(analysis, events, latest_complete_date=latest_complete_date)
    backtest = build_backtest(analysis, initial_cash=initial_cash)
    probabilities = build_probabilities(analysis)
    recommendation = build_recommendation(analysis, probabilities)
    vpa_events = build_vpa_events(analysis)
    status = "completed"
    if not analysis.signals:
        status = "partial"
    elif backtest.get("status") == "unavailable":
        status = "partial"
    return {
        "status": status,
        "security_id": analysis.security_id,
        "name": analysis.name,
        "as_of": analysis.as_of_date.isoformat(),
        "alerts": alerts,
        "events": events,
        "backtest": backtest,
        "vpa_events": vpa_events,
        "probabilities": probabilities,
        "recommendation": recommendation,
        "notes": list(analysis.notes),
    }
