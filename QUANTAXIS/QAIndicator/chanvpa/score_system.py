"""三评分体系合成：Chan 40% + VPA 35% + Trend 25%，含有序门控与阶段。"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from .chan_score import score_chan
from .demand_score import score_demand
from .score_math import module_result
from .supply_score import score_supply
from .trend_score import score_trend

__all__ = ["build_advice", "build_score_system", "evaluate_gates", "score_bands"]

PHASES = {
    1: "下跌/供应占优",
    2: "供应减弱",
    3: "供应衰竭",
    4: "需求尝试",
    5: "结构买点候选",
    6: "趋势确认",
    7: "趋势延续/风险退出",
}


def _supply_band(score: float) -> str:
    if score >= 81:
        return "高度衰竭"
    if score >= 61:
        return "供应衰竭"
    if score >= 41:
        return "供应减弱"
    if score >= 21:
        return "供应偏强"
    return "供应强劲"


def _demand_band(score: float) -> str:
    if score >= 81:
        return "需求强劲"
    if score >= 61:
        return "需求进入"
    if score >= 41:
        return "需求尝试"
    if score >= 21:
        return "需求较弱"
    return "需求缺失"


def _trend_band(score: float) -> str:
    if score >= 81:
        return "上涨趋势较强"
    if score >= 61:
        return "上涨趋势初步确认"
    if score >= 41:
        return "趋势修复"
    if score >= 21:
        return "趋势偏弱"
    return "下跌趋势"


def _chan_band(score: float) -> str:
    if score >= 85:
        return "结构强"
    if score >= 70:
        return "结构良好"
    if score >= 50:
        return "结构初步"
    return "结构不足"


def _vpa_band(supply: float, demand: float) -> str:
    if supply >= 60 and demand >= 60:
        return "供需共振"
    if supply >= 60:
        return "供应衰竭但需求未接管"
    if demand >= 60:
        return "需求主动但供应未确认减弱"
    return "供需均不充分"


def score_bands(supply: float, demand: float, chan: float, trend: float) -> dict[str, str]:
    vpa = 0.5 * supply + 0.5 * demand
    return {
        "chan": _chan_band(chan),
        "supply": _supply_band(supply),
        "demand": _demand_band(demand),
        "vpa": _vpa_band(supply, demand),
        "trend": _trend_band(trend),
        "composite": f"VPA {vpa:.1f}",
    }


def evaluate_gates(
    *,
    chan_score: Optional[float],
    supply_score: Optional[float],
    demand_score: Optional[float],
    vpa_score: Optional[float],
    trend_score: Optional[float],
    buy_status: str,
    buy_type: Optional[str],
    params: Any,
) -> dict[str, Any]:
    reasons: list[str] = []
    unmet: list[str] = []

    def _decision(code: str, label: str, phase: Optional[int]) -> dict[str, Any]:
        return {
            "decision": code,
            "label": label,
            "phase": phase,
            "phase_label": PHASES.get(phase) if phase else None,
            "reasons": reasons,
            "unmet": unmet,
        }

    if buy_status == "invalidated":
        reasons.append("买点已跌破失效价")
        return _decision("risk_exit", "风险退出", 7)

    if None in (chan_score, supply_score, demand_score, vpa_score, trend_score):
        if buy_status == "unsupported":
            unmet.append("B1/B3 评分未实现（unsupported）")
        else:
            unmet.append("必需模块数据不足")
        return _decision("insufficient", "不可评估", None)

    if buy_status != "confirmed":
        unmet.append("缠论买点尚未确认")
    if buy_status == "confirmed" and (
        chan_score >= params.gate_trend_chan
        and vpa_score >= params.gate_trend_vpa
        and trend_score >= params.gate_trend_score
    ):
        return _decision("trend_confirmed", "趋势确认", 6)
    if (buy_status == "confirmed" and chan_score >= params.gate_candidate_chan
            and supply_score >= params.gate_supply_min
            and demand_score >= params.gate_demand_confirm):
        return _decision("demand_confirmed", "需求确认候选", 5)
    if (buy_status == "confirmed" and chan_score >= params.gate_candidate_chan
            and supply_score >= params.gate_supply_min
            and demand_score >= params.gate_demand_min):
        return _decision("candidate", "候选买点", 5)
    if supply_score >= params.gate_supply_min and demand_score < params.gate_demand_min:
        unmet.append("需求未进入（Demand < 阈值）")
        return _decision("supply_watch", "供应衰竭观察", 3)
    if demand_score >= params.gate_demand_min and supply_score < params.gate_supply_min:
        unmet.append("供应未确认衰竭（Supply < 阈值）")
        return _decision("demand_attempt", "需求尝试/反弹观察", 4)
    if (chan_score >= params.gate_watch_chan
            or supply_score >= params.gate_watch_supply):
        return _decision("watch", "普通观察", 2)
    return _decision("decline", "下跌/供应占优", 1)


def _composite_band(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    if score >= 80:
        return "强"
    if score >= 70:
        return "较强"
    if score >= 60:
        return "中性"
    if score >= 50:
        return "偏弱"
    return "弱"


_ADVICE = {
    "risk_exit": ("avoid", "风险退出", "买点已失效，优先核对止损与风险暴露，不参与"),
    "insufficient": ("unknown", "数据不足", "保持观察，补齐数据后再评估，不补分"),
    "trend_confirmed": ("positive", "趋势确认", "结构、供需与趋势共振；仅作研究观察，仍需仓位与风险约束"),
    "demand_confirmed": ("positive", "需求确认候选", "结构成立且需求进入；等待执行条件与风险收益比确认"),
    "candidate": ("watch", "候选买点", "结构、供应与需求初步配合；观察后续需求延续"),
    "supply_watch": ("caution", "供应衰竭观察", "卖压减弱但需求未接管；等待需求确认，不以缩量抄底"),
    "demand_attempt": ("caution", "需求尝试", "买方主动但供应未确认衰竭；警惕冲高受阻"),
    "watch": ("neutral", "普通观察", "仅作跟踪，未形成买点"),
    "decline": ("negative", "下跌/供应占优", "暂不参与，等待供应减弱"),
}


def build_advice(
    *,
    composite: Optional[float],
    gates: dict[str, Any],
    chan: Optional[float],
    supply: Optional[float],
    demand: Optional[float],
    trend: Optional[float],
) -> dict[str, Any]:
    """总评建议：门控优先于综合分；只给研究口径，不构成交易指令。"""
    decision = str(gates.get("decision") or "insufficient")
    tone, label, action = _ADVICE.get(decision, _ADVICE["insufficient"])
    band = _composite_band(composite)
    parts = []
    for name, value in (("Chan", chan), ("Supply", supply), ("Demand", demand), ("Trend", trend)):
        parts.append(f"{name} {value:.1f}" if value is not None else f"{name} 不可评估")
    summary = " · ".join(parts)
    notes = ["建议由门控规则生成，门控优先于综合分。",
             "分数与概率为研究假设，不构成买卖指令。"]
    return {
        "level": decision,
        "tone": tone,
        "label": label,
        "action": action,
        "composite": composite,
        "composite_band": band,
        "summary": summary,
        "notes": notes,
    }


def _data_gaps(modules: dict[str, dict[str, Any]]) -> list[str]:
    gaps: list[str] = []
    for name, module in modules.items():
        for part_name, part in (module.get("parts") or {}).items():
            if part.get("status") != "available":
                gaps.append(f"{name}.{part_name}:{part.get('status')}")
        for sub in ("supply", "demand"):
            for part_name, part in ((module.get(sub) or {}).get("parts") or {}).items():
                if part.get("status") != "available":
                    gaps.append(f"{name}.{sub}.{part_name}:{part.get('status')}")
    return gaps


def build_score_system(
    chan_result: Any,
    features: Any,
    bars: list[Any],
    observations: Any,
    as_of: date,
    params: Any,
) -> dict[str, Any]:
    chan = score_chan(chan_result, bars, as_of, params)
    supply = score_supply(chan_result, features, params)
    demand = score_demand(chan_result, bars, features, params)
    trend = score_trend(bars, params)

    vpa_parts = {
        "supply": {"score": supply["score"], "max": 100.0,
                   "status": "available" if supply["status"] != "insufficient" else "missing",
                   "evidence": {"completeness": supply["completeness"]},
                   "band": _supply_band(supply["score"])},
        "demand": {"score": demand["score"], "max": 100.0,
                   "status": "available" if demand["status"] != "insufficient" else "missing",
                   "evidence": {"completeness": demand["completeness"]},
                   "band": _demand_band(demand["score"])},
    }
    both_ready = (supply["status"] != "insufficient"
                  and demand["status"] != "insufficient")
    vpa = {
        "score": round(params.vpa_supply * supply["score"]
                       + params.vpa_demand * demand["score"], 2),
        "max": 100.0,
        "completeness": round(min(supply["completeness"], demand["completeness"]), 4),
        "status": "completed" if both_ready else "insufficient",
        "parts": vpa_parts,
    }

    chan_score = None if chan["status"] == "insufficient" else chan["score"]
    supply_score = None if supply["status"] == "insufficient" else supply["score"]
    demand_score = None if demand["status"] == "insufficient" else demand["score"]
    vpa_score = None if (supply_score is None or demand_score is None) else vpa["score"]
    trend_score = None if trend["status"] == "insufficient" else trend["score"]

    composite = None
    if None not in (chan_score, supply_score, demand_score, vpa_score, trend_score):
        composite = round(params.top_chan * chan_score
                          + params.top_vpa * vpa_score
                          + params.top_trend * trend_score, 2)

    gates = evaluate_gates(
        chan_score=chan_score, supply_score=supply_score, demand_score=demand_score,
        vpa_score=vpa_score, trend_score=trend_score,
        buy_status=chan["buy_status"], buy_type=chan["buy_type"], params=params,
    )

    modules = {
        "chan": chan,
        "vpa": {**vpa, "supply": supply, "demand": demand},
        "trend": trend,
    }
    gaps = _data_gaps(modules)
    positive: list[str] = []
    negative: list[str] = []
    if supply_score is not None:
        (positive if supply_score >= params.gate_supply_min else negative).append(
            f"Supply {supply_score:.1f}（{_supply_band(supply_score)}）")
    if demand_score is not None:
        (positive if demand_score >= params.gate_demand_min else negative).append(
            f"Demand {demand_score:.1f}（{_demand_band(demand_score)}）")
    if chan.get("buy_type"):
        positive.append(f"买点 {chan['buy_type']}（{chan['buy_status']}）")
    elif chan["buy_status"] == "none":
        negative.append("最近窗口内无已确认买点")
    if trend_score is not None:
        (positive if trend_score >= params.gate_trend_score else negative).append(
            f"Trend {trend_score:.1f}（{_trend_band(trend_score)}）")
    negative.extend(gates["unmet"])

    completeness = min(
        chan["completeness"],
        supply["completeness"],
        demand["completeness"],
        trend["completeness"],
    )
    if completeness >= 0.85:
        level = "high"
    elif completeness >= 0.6:
        level = "medium"
    else:
        level = "low"
    notes = []
    if gaps:
        notes.append("存在缺失/未支持子项：" + "、".join(gaps[:8]))
    if chan["buy_status"] == "unsupported":
        notes.append("B1/B3 评分未实现，Chan Score 不参与综合分")

    status = "completed"
    if composite is None:
        status = "insufficient"
    elif gaps:
        status = "partial"

    advice = build_advice(
        composite=composite, gates=gates, chan=chan_score, supply=supply_score,
        demand=demand_score, trend=trend_score)

    return {
        "advice": advice,
        "version": params.version,
        "hash": params.params_hash(),
        "as_of": as_of.isoformat(),
        "status": status,
        "composite": composite,
        "modules": {
            "chan": {**chan, "band": _chan_band(chan["score"])
                     if chan["status"] != "insufficient" else None},
            "vpa": {**modules["vpa"],
                    "band": (_vpa_band(supply["score"], demand["score"])
                             if supply_score is not None and demand_score is not None else None)},
            "trend": {**trend, "band": _trend_band(trend["score"])
                      if trend["status"] != "insufficient" else None},
        },
        "gates": gates,
        "reasons": {"positive": positive, "negative": negative},
        "credibility": {"level": level, "completeness": completeness, "notes": notes},
        "buy": {"type": chan["buy_type"], "status": chan["buy_status"]},
        "data_gaps": gaps,
    }
