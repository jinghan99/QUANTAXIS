"""Chan Score（100）：走势结构、笔中枢、背驰、买点质量、结构风险。"""
from __future__ import annotations

from datetime import date
from typing import Any

from .score_math import latest_buy_signal, make_part, module_result

__all__ = ["score_chan"]

_TYPE_BONUS = {"B2": 0.25, "B3": 0.20, "B1": 0.15}


def score_chan(chan_result: Any, bars: list[Any], as_of: date, params: Any) -> dict[str, Any]:
    trends = list(getattr(chan_result, "trends", []) or [])
    zones = list(getattr(chan_result, "zs_list", []) or [])
    bis = list(getattr(chan_result, "bis", []) or [])
    last_trend = trends[-1] if trends else None
    last_zone = zones[-1] if zones else None
    close = float(bars[-1].close) if bars else 0.0
    latest = latest_buy_signal(chan_result, as_of, params.buy_lookback_bars)

    structure_ratio = 0.0
    if last_trend is not None and getattr(last_trend, "kind", ""):
        structure_ratio += 0.4
    if last_zone is not None and int(getattr(last_zone, "level", 0) or 0) == 1:
        structure_ratio += 0.3
    if len(bars) >= 120:
        structure_ratio += 0.3
    parts = {
        "structure_level": make_part(params.chan_structure * structure_ratio,
                                     params.chan_structure,
                                     evidence={"trend": getattr(last_trend, "kind", None),
                                               "bars": len(bars)}),
    }

    bi_ratio = 0.0
    if len(bis) >= 3:
        bi_ratio += 0.4
    if last_zone is not None:
        bi_ratio += 0.3
        if int(getattr(last_zone, "seg_cnt", 0) or 0) >= 3:
            bi_ratio += 0.3
    parts["bi_zs"] = make_part(params.chan_bi_zs * bi_ratio, params.chan_bi_zs,
                               evidence={"bis": len(bis), "zones": len(zones),
                                         "seg_cnt": getattr(last_zone, "seg_cnt", 0)})

    divergence = 0.0
    divergence_status = "available"
    if latest is not None and latest["type"] == "B1":
        strength = float(getattr(latest["signal"], "strength", 0.0) or 0.0)
        divergence = min(1.0, max(0.0, strength))
    parts["divergence"] = make_part(params.chan_divergence * divergence,
                                    params.chan_divergence, divergence_status,
                                    evidence={"basis": "B1_strength" if divergence else "none"})

    buy_status = "none"
    buy_ratio = 0.0
    buy_part_status = "available"
    buy_evidence: dict[str, Any] = {}
    if latest is None:
        buy_evidence = {"reason": "最近窗口内无已确认买点"}
    else:
        buy_status = "confirmed"
        strength = float(getattr(latest["signal"], "strength", 0.0) or 0.0)
        if latest["type"] == "B1":
            buy_ratio = 0.5 + 0.3 * min(1.0, max(0.0, strength / 0.66)) + 0.2
        elif latest["type"] == "B3":
            zone = zones[-1] if zones else None
            above_zone = bool(zone is not None and close > float(getattr(zone, "zg", 0.0) or 0.0))
            buy_ratio = 0.5 + (0.3 if above_zone else 0.1) + 0.2
        else:
            buy_ratio = 0.6 + _TYPE_BONUS.get(latest["type"], 0.0) + 0.15
        buy_evidence = {"type": latest["type"], "age_bars": latest["age_bars"],
                        "confirmed_on": latest["confirmed_on"].isoformat(),
                        "strength": round(strength, 4)}
    parts["buy_type"] = make_part(params.chan_buy_type * min(1.0, buy_ratio),
                                  params.chan_buy_type, buy_part_status, buy_evidence)

    invalidated = (latest is not None and latest["price_invalidate"] > 0
                   and close > 0 and close < latest["price_invalidate"])
    risk_ratio = 1.0 if (latest is not None and not invalidated) else 0.0
    parts["risk"] = make_part(params.chan_risk * risk_ratio, params.chan_risk,
                              evidence={"invalidated": invalidated,
                                        "price_invalidate": latest["price_invalidate"] if latest else None})
    if invalidated:
        buy_status = "invalidated"

    result = module_result(parts, params.minimum_completeness)
    result.update({"buy_status": buy_status,
                   "buy_type": latest["type"] if latest else None,
                   "close": close})
    return result
