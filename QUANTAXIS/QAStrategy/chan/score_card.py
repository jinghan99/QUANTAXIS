"""单股质量分卡片（V2.0）：给当前标的的最新买点打分并给出分项。

口径
----
- 只读：日线 + （可选）60 分钟；不写库、不改信号；
- 候选：最近确认的 B1/B2/B3（各取最新一条）与趋势延续 T4（若当日成立）；
- 主展示取**分数最高**的候选，并列出其余候选的分数，便于对照；
- 没有候选时返回 ``status=empty`` 并说明原因，不伪造分数。
"""
from __future__ import annotations

from typing import Optional, Sequence

from ...QAIndicator.chan.engine import analyze
from ...QAIndicator.chan.params import ChanParams
from .score_v2 import (
    attach_minute,
    build_metrics,
    detect_trend_continuation,
    score_candidate_v2,
)

__all__ = ["build_score_card"]

BUY_TYPES = ("B1", "B2", "B3")


class _T4Signal:
    def __init__(self, candidate: dict):
        self.type = "T4"
        self.direction = 1
        self.uid = f"T4-{candidate['dt'].date().isoformat()}"
        self.price_trigger = candidate["price_trigger"]
        self.price_invalidate = candidate["price_invalidate"]
        self.dt = candidate["dt"]
        self.dt_confirm = candidate["dt_confirm"]
        self.strength = candidate["strength"]
        self.evidence = candidate["evidence"]


def _trend_fields(metrics) -> dict:
    return {
        "ret20": None if metrics.ret(20) is None else round(metrics.ret(20), 6),
        "ret60": None if metrics.ret(60) is None else round(metrics.ret(60), 6),
        "vs_ma60": (None if metrics.ma[60] is None
                    else round(metrics.close / metrics.ma[60] - 1, 6)),
        "from_high120": (None if not metrics.high120
                         else round(metrics.close / metrics.high120 - 1, 6)),
    }


def build_score_card(
    bars: Sequence,
    params: ChanParams | None = None,
    minute_bars: Optional[Sequence] = None,
    basis: str = "bi",
) -> dict:
    """计算当前标的的最新买点质量分。"""
    params = params or ChanParams(zs_basis=basis)
    result = analyze(list(bars), params)
    index_by_dt = {bar.dt: i for i, bar in enumerate(bars)}

    latest: dict[str, object] = {}
    for signal in result.signals:
        if signal.type not in BUY_TYPES or signal.dt_confirm is None:
            continue
        # 每类取确认日最新的一条（不依赖信号列表顺序）
        current = latest.get(signal.type)
        if current is None or signal.dt_confirm > current.dt_confirm:
            latest[signal.type] = signal

    candidates = []
    for sig_type, signal in latest.items():
        idx = index_by_dt.get(signal.dt_confirm)
        metrics = build_metrics(
            result, bars, minute_bars, as_of_idx=idx if idx is not None else None
        )
        scored = score_candidate_v2(result, signal, metrics)
        candidates.append({
            "model": scored["model"],
            "side": scored["side"],
            "score": scored["score"],
            "grade": scored["grade"],
            "grade_conservative": scored.get("grade_conservative", False),
            "completeness": scored["completeness"],
            "risk_reward": scored["risk_reward"],
            "parts": scored["parts"],
            "hard_filter": scored["hard_filter"],
            "signal_type": sig_type,
            "signal_status": getattr(signal, "status", None),
            "confirmed_on": signal.dt_confirm.date().isoformat(),
            "observed_on": signal.dt.date().isoformat(),
            "scored_as_of": (metrics.as_of_dt.date().isoformat()
                             if getattr(metrics, "as_of_dt", None) else None),
            "trend": _trend_fields(metrics),
            "price_trigger": round(float(signal.price_trigger), 4),
            "price_invalidate": round(float(signal.price_invalidate), 4),
            "strength": round(float(signal.strength), 6),
        })

    current_metrics = build_metrics(result, bars, minute_bars)
    trend_candidate = detect_trend_continuation(result, bars)
    if trend_candidate is not None:
        scored = score_candidate_v2(result, _T4Signal(trend_candidate), current_metrics)
        candidates.append({
            "model": scored["model"],
            "side": scored["side"],
            "score": scored["score"],
            "grade": scored["grade"],
            "grade_conservative": scored.get("grade_conservative", False),
            "completeness": scored["completeness"],
            "risk_reward": scored["risk_reward"],
            "parts": scored["parts"],
            "hard_filter": scored["hard_filter"],
            "signal_type": "T4",
            "signal_status": "confirmed",
            "confirmed_on": trend_candidate["dt_confirm"].date().isoformat(),
            "observed_on": trend_candidate["dt"].date().isoformat(),
            "scored_as_of": (current_metrics.as_of_dt.date().isoformat()
                             if getattr(current_metrics, "as_of_dt", None) else None),
            "trend": _trend_fields(current_metrics),
            "price_trigger": round(float(trend_candidate["price_trigger"]), 4),
            "price_invalidate": round(float(trend_candidate["price_invalidate"]), 4),
            "strength": round(float(trend_candidate["strength"]), 6),
        })

    meta = {
        "symbol": getattr(result, "symbol", None),
        "basis": basis,
        "as_of": bars[-1].dt.date().isoformat() if bars else None,
        "params_hash": params.params_hash(),
        "minute_data": "available" if getattr(current_metrics, "minute_ready", False) else "missing",
        "trend": _trend_fields(current_metrics),
        "score_basis": "as_of_signal_confirm",
        "notes": [
            "质量分按《评分系统 V2.0》权重计算，分数不代表胜率",
            "60 分钟子项按 stock_min 实际数据计分；缺失时不加分并降低完整度",
        ],
    }

    if not candidates:
        return {
            "status": "empty",
            "meta": meta,
            "primary": None,
            "alternatives": [],
        }

    # 主展示优先有效信号：失效/过期信号只作历史，不能成为“当前最高质量信号”；
    # 其次选结构过滤通过的高分项；全部未通过时仍展示最高分并给出原因。
    candidates.sort(key=lambda item: (
        0 if item.get("signal_status") not in ("invalidated", "expired") else 1,
        0 if (item.get("hard_filter") or {}).get("passed") else 1,
        -float(item["score"] or 0),
        item["signal_type"],
    ))
    stale = ("invalidated", "expired")
    if all(item.get("signal_status") in stale for item in candidates):
        # 全部候选都已失效/过期：不再把历史信号当作“当前最高质量信号”。
        return {
            "status": "stale",
            "meta": meta,
            "primary": None,
            "alternatives": [
                {
                    "model": item["model"],
                    "side": item["side"],
                    "score": item["score"],
                    "grade": item["grade"],
                    "signal_type": item["signal_type"],
                    "signal_status": item.get("signal_status"),
                    "confirmed_on": item["confirmed_on"],
                    "filtered": not (item.get("hard_filter") or {}).get("passed", True),
                }
                for item in candidates
            ],
        }

    primary = candidates[0]
    return {
        "status": "available",
        "meta": meta,
        "primary": primary,
        "alternatives": [
            {
                "model": item["model"],
                "side": item["side"],
                "score": item["score"],
                "grade": item["grade"],
                "signal_type": item["signal_type"],
                "signal_status": item.get("signal_status"),
                "confirmed_on": item["confirmed_on"],
                "filtered": not (item.get("hard_filter") or {}).get("passed", True),
            }
            for item in candidates[1:]
        ],
    }
