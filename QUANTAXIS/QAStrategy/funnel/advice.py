"""漏斗候选的研究级建议卡：确定性档位、价位与历史回放。

LLM 只负责解释本模块算出的数字，不参与档位和价位计算。
所有价格均为前复权口径，输出标注“研究近似”。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from typing import Any

ADVICE_VERSION = "funnel-advice-v1"
PROMPT_VERSION = "funnel-advice-narrative-v1"

RISK_BUDGET = 0.01
ENTRY_TOLERANCE = 0.005
OVEREXTENDED_PCT = 15.0
MIN_RR = 2.0
HORIZON_DAYS = 10
MIN_SAMPLES = 5

TIER_BUY = "buy"
TIER_WATCH = "watch"
TIER_AVOID = "avoid"

TIER_LABELS = {
    TIER_BUY: "建议入手（研究）",
    TIER_WATCH: "观察",
    TIER_AVOID: "回避",
}

DISCLAIMER = "研究结论，不构成投资建议；不创建账户、不下单、不承诺收益。"

REASON_LABELS = {
    "buy_eligible": "满足买入条件",
    "sector_watch_only": "板块仅观察",
    "liquidity_hard_gate": "流动性不足",
    "not_in_target_sector": "不在当前周期目标板块",
}


class AdviceUnavailable(RuntimeError):
    """缺少候选、快照或计划，无法生成建议。"""


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _reasons(candidate: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for item in candidate.get("reasons") or []:
        text = str(item)
        prefix = text.split("=")[0].split(":")[0]
        labels.append(REASON_LABELS.get(prefix, text))
    return labels[:6]


def classify(candidate: dict[str, Any], *, run_status: str | None = None,
             has_plan: bool | None = None) -> tuple[str, list[str]]:
    """返回 (档位, 依据)。规则固定，模型不得改写。"""
    signal = candidate.get("signal")
    details = candidate.get("details") or {}
    technical = details.get("technical") or {}
    if has_plan is None:
        plan = details.get("adjusted_price_plan") or {}
        has_plan = bool(
            (_num(plan.get("entry_price")) or _num(technical.get("entry_price")))
            and (_num(plan.get("stop_loss")) or _num(technical.get("stop_loss")))
            and (_num(plan.get("target_price")) or _num(technical.get("target_price")))
        )
    reasons: list[str] = []

    if signal == "skip":
        return TIER_AVOID, ["漏斗信号为跳过（skip）"]
    if signal == "watch":
        return TIER_WATCH, ["漏斗信号为观察（watch）"]
    if signal != "buy":
        return TIER_WATCH, [f"漏斗信号为 {signal or '未知'}，不构成入手条件"]
    if not has_plan:
        return TIER_WATCH, ["缺少可用的入场/失效价格计划"]

    rr = _num(technical.get("rr_ratio"))
    extended = _num(technical.get("price_vs_ma20"))
    reasons.append("漏斗信号为买入（buy）")
    if rr is not None and rr < MIN_RR:
        reasons.append(f"风险收益比 {rr:.2f} < {MIN_RR:.0f}")
        return TIER_WATCH, reasons
    if extended is not None and extended > OVEREXTENDED_PCT:
        reasons.append(f"距 MA20 +{extended:.1f}%，追高风险")
        return TIER_WATCH, reasons
    if rr is not None:
        reasons.append(f"风险收益比 {rr:.2f} ≥ {MIN_RR:.0f}")
    if extended is not None:
        reasons.append(f"距 MA20 +{extended:.1f}%，未显著偏离")
    if run_status and run_status != "completed":
        reasons.append(f"扫描状态为 {run_status}，候选可能不完整")
    return TIER_BUY, reasons


def _position_pct(entry: float | None, stop: float | None) -> float | None:
    if not entry or not stop or entry <= stop:
        return None
    distance = (entry - stop) / entry
    if distance <= 0:
        return None
    return round(min(RISK_BUDGET / distance, 0.20) * 100, 1)


def build_card(*, security_id: str, name: str, run: dict[str, Any],
               candidate: dict[str, Any], bars: list[dict[str, Any]]) -> dict[str, Any]:
    details = candidate.get("details") or {}
    technical = details.get("technical") or {}
    plan = details.get("adjusted_price_plan") or {}
    executable = details.get("executable_price_plan") or {}

    entry = _num(plan.get("entry_price")) or _num(technical.get("entry_price"))
    stop = _num(plan.get("stop_loss")) or _num(technical.get("stop_loss"))
    target = _num(plan.get("target_price")) or _num(technical.get("target_price"))
    has_plan = bool(entry and stop and target)
    tier, tier_reasons = classify(candidate, run_status=run.get("status"), has_plan=has_plan)

    close = _num((bars[-1] if bars else {}).get("close")) or _num(details.get("raw_close"))
    rr = _num(technical.get("rr_ratio"))
    if rr is None and entry and stop and target and entry > stop:
        rr = round((target - entry) / (entry - stop), 2)

    entry_low = _round(entry * (1 - ENTRY_TOLERANCE)) if entry else None
    entry_high = _round(entry * (1 + ENTRY_TOLERANCE)) if entry else None

    risks: list[str] = []
    if run.get("status") and run["status"] != "completed":
        risks.append(f"最近扫描状态为 {run['status']}，候选与资金/板块数据可能不完整")
    if not bars:
        risks.append("没有可用的前复权日线，无法复核价位")
    extended = _num(technical.get("price_vs_ma20"))
    if extended is not None and extended > OVEREXTENDED_PCT:
        risks.append(f"距 MA20 +{extended:.1f}%，回撤风险偏高")
    if not has_plan:
        risks.append("缺少完整入场/失效/目标计划，档位已降为观察")
    if candidate.get("production_eligible") is False:
        risks.append("该候选未通过生产准入（production_eligible=false），仅作研究参考")
    if candidate.get("capacity_pass") is False:
        risks.append("容量检查未通过，实际成交可能受限")
    risks.append("新闻与公告数据尚未接入，建议卡不含消息面")
    risks.append("回放为研究近似：不计费用、滑点、T+1 与涨跌停")

    return {
        "advice_version": ADVICE_VERSION,
        "security_id": security_id,
        "name": name,
        "run_id": run.get("run_id"),
        "as_of_date": (run.get("parameters") or {}).get("as_of_date"),
        "target_date": (run.get("parameters") or {}).get("target_date"),
        "run_status": run.get("status"),
        "parameter_version": run.get("parameter_version"),
        "signal": candidate.get("signal"),
        "tier": tier,
        "tier_label": TIER_LABELS[tier],
        "tier_reasons": tier_reasons,
        "scores": candidate.get("scores") or {},
        "close": _round(close),
        "plan": {
            "basis": "qfq",
            "entry_price": _round(entry),
            "entry_low": entry_low,
            "entry_high": entry_high,
            "stop_loss": _round(stop),
            "target_price": _round(target),
            "rr_ratio": _round(rr),
            "position_pct": _position_pct(entry, stop),
            "risk_budget_pct": RISK_BUDGET * 100,
            "executable_entry": _round(_num(executable.get("entry_price"))),
            "executable_stop": _round(_num(executable.get("stop_loss"))),
            "executable_target": _round(_num(executable.get("target_price"))),
        },
        "technical": {
            "atr": _round(_num(technical.get("atr"))),
            "ma20": _round(_num(technical.get("ma20"))),
            "price_vs_ma20": _round(extended, 1),
            "support_1": _round(_num(technical.get("support_1"))),
            "resistance_1": _round(_num(technical.get("resistance_1"))),
            "adx": _round(_num(technical.get("adx")), 1),
            "risk_level": details.get("risk_level"),
        },
        "evidence": _reasons(candidate),
        "risks": risks,
        "data_quality": {
            "news": "unavailable",
            "intraday": "not_used",
            "note": "建议卡只使用漏斗候选与本地前复权日线",
        },
        "disclaimer": DISCLAIMER,
    }


def advice_hash(card: dict[str, Any]) -> str:
    """只对确定性部分做哈希，用于缓存 AI 解读。"""
    payload = {
        "security_id": card.get("security_id"),
        "run_id": card.get("run_id"),
        "tier": card.get("tier"),
        "plan": card.get("plan"),
        "scores": card.get("scores"),
        "evidence": card.get("evidence"),
    }
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), default=str).encode("utf-8")).hexdigest()[:32]


def replay(history: list[dict[str, Any]], bars: list[dict[str, Any]],
           horizon: int = HORIZON_DAYS) -> dict[str, Any]:
    """历史回放：次日开盘入场，触及失效/目标或持有 N 日收盘退出。"""
    ordered = sorted((bar for bar in bars if bar.get("date")),
                     key=lambda row: str(row["date"]))
    index = {str(bar["date"]): position for position, bar in enumerate(ordered)}
    trades: list[dict[str, Any]] = []
    for item in history:
        run = item.get("run") or {}
        candidate = item.get("candidate") or {}
        if candidate.get("signal") != "buy":
            continue
        as_of = (run.get("parameters") or {}).get("as_of_date")
        details = candidate.get("details") or {}
        plan = details.get("adjusted_price_plan") or {}
        entry_plan = _num(plan.get("entry_price"))
        stop = _num(plan.get("stop_loss"))
        target = _num(plan.get("target_price"))
        if not as_of or not entry_plan or not stop or not target or stop >= entry_plan:
            continue
        later = [bar for bar in ordered if str(bar["date"]) > str(as_of)]
        if not later:
            continue
        entry_bar = later[0]
        entry = _num(entry_bar.get("open")) or _num(entry_bar.get("close"))
        if not entry or stop >= entry or target <= entry:
            continue
        exit_price: float | None = None
        exit_date: str | None = None
        result = "open"
        for bar in later[:horizon]:
            low, high = _num(bar.get("low")), _num(bar.get("high"))
            if low is not None and low <= stop:
                exit_price, exit_date, result = stop, str(bar["date"]), "stop"
                break
            if high is not None and high >= target:
                exit_price, exit_date, result = target, str(bar["date"]), "target"
                break
        if exit_price is None:
            exit_price = _num(later[min(horizon, len(later)) - 1].get("close"))
            exit_date = str(later[min(horizon, len(later)) - 1]["date"])
            result = "timeout"
        if not exit_price:
            continue
        trades.append({
            "as_of": str(as_of),
            "entry_date": str(entry_bar["date"]),
            "entry": round(entry, 2),
            "exit_date": exit_date,
            "exit": round(exit_price, 2),
            "return_pct": round((exit_price / entry - 1) * 100, 2),
            "result": result,
        })
    samples = len(trades)
    wins = sum(1 for trade in trades if trade["return_pct"] > 0)
    returns = [trade["return_pct"] for trade in trades]
    return {
        "status": "available" if samples >= MIN_SAMPLES else "insufficient_samples",
        "samples": samples,
        "win_rate_pct": round(wins / samples * 100, 1) if samples else None,
        "avg_return_pct": round(sum(returns) / samples, 2) if samples else None,
        "best_pct": max(returns) if returns else None,
        "worst_pct": min(returns) if returns else None,
        "horizon_days": horizon,
        "min_samples": MIN_SAMPLES,
        "entry_rule": "扫描日次一交易日开盘价",
        "exit_rule": "触及失效价/目标价，或持有 N 日收盘退出",
        "note": "研究近似：前复权、不计费用/滑点/T+1/涨跌停；不构成收益承诺。",
        "trades": trades[-20:],
    }


def replay_for(history: list[dict[str, Any]], bars: list[dict[str, Any]],
               horizon: int = HORIZON_DAYS) -> dict[str, Any]:
    if not history:
        return {
            "status": "unavailable", "samples": 0, "win_rate_pct": None,
            "avg_return_pct": None, "best_pct": None, "worst_pct": None,
            "horizon_days": horizon, "min_samples": MIN_SAMPLES,
            "entry_rule": "扫描日次一交易日开盘价",
            "exit_rule": "触及失效价/目标价，或持有 N 日收盘退出",
            "note": "没有历史买入候选，无法回放。", "trades": [],
        }
    return replay(history, bars, horizon)
