"""Leader-identification factors D1–D13 and board strength.

The implementation is intentionally conservative: only completed bars up to
``as_of`` are used, missing bars are skipped, and every score component is
returned as evidence so the page can explain a rank instead of showing a naked
number.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar
from .limits import is_limit_down, is_limit_up, limit_ratio
from .series import median, percentile_rank, safe_div

__all__ = ["analyze_board", "board_strength", "score_candidates", "stock_metrics"]


def _limit_flags(bars: Sequence[Bar], ratio: float,
                 security_id: Optional[str] = None,
                 ex_rights: Optional[set[tuple[str, str]]] = None) -> list[dict[str, Any]]:
    flags: list[dict[str, Any]] = []
    previous: Optional[Bar] = None
    consec = 0
    for bar in bars:
        if (security_id is not None and ex_rights is not None
                and (security_id, bar.date) in ex_rights):
            flags.append({"date": bar.date, "ret": None, "limit_up": False,
                          "limit_down": False, "consec": 0, "amount": bar.amount,
                          "close": bar.close, "bar": bar, "ex_rights": True})
            consec = 0
            previous = bar
            continue
        if previous is None:
            flags.append({"date": bar.date, "ret": None, "limit_up": False,
                          "limit_down": False, "consec": 0, "amount": bar.amount,
                          "close": bar.close, "bar": bar})
        else:
            ret = bar.close / previous.close - 1 if previous.close > 0 else None
            up = is_limit_up(bar, previous.close, ratio)
            down = is_limit_down(bar, previous.close, ratio)
            consec = consec + 1 if up else 0
            flags.append({"date": bar.date, "ret": ret, "limit_up": up,
                          "limit_down": down, "consec": consec,
                          "amount": bar.amount, "close": bar.close, "bar": bar})
        previous = bar
    return flags


def stock_metrics(
    security_id: str,
    bars: Sequence[Bar],
    *,
    name: Optional[str] = None,
    as_of: Optional[str] = None,
    lookback: int = 20,
    ex_rights: Optional[set[tuple[str, str]]] = None,
) -> Optional[dict[str, Any]]:
    """Latest-bar metrics for one security; ``None`` when no usable bar."""
    ratio = limit_ratio(security_id, name)
    usable = [bar for bar in bars if as_of is None or bar.date <= as_of]
    if len(usable) < 2:
        return None
    flags = _limit_flags(usable, ratio, security_id, ex_rights)
    latest = flags[-1]
    window = flags[-max(2, lookback):]
    amounts = [item["amount"] for item in window if item["amount"] > 0]
    return {
        "security_id": security_id,
        "name": name,
        "close": latest["close"],
        "ret": latest["ret"],
        "limit_up": latest["limit_up"],
        "limit_down": latest["limit_down"],
        "consec_limit": latest["consec"],
        "amount": latest["amount"],
        "amount_ma20": sum(amounts) / len(amounts) if amounts else None,
        "bars": len(usable),
        "flag_series": flags,
    }


def _first_limit_rank(series: Mapping[str, list[dict[str, Any]]],
                      lookback: int = 20) -> dict[str, int]:
    first: dict[str, str] = {}
    for security_id, flags in series.items():
        window = flags[-max(1, lookback):]
        hit = next((item["date"] for item in window if item["limit_up"]), None)
        if hit is not None:
            first[security_id] = hit
    ordered = sorted(first.items(), key=lambda item: (item[1], item[0]))
    return {security_id: index + 1 for index, (security_id, _) in enumerate(ordered)}


def _board_daily_maps(series: Mapping[str, list[dict[str, Any]]]) -> tuple[dict[str, list[float]], dict[str, str]]:
    by_date: dict[str, list[float]] = {}
    top_by_date: dict[str, str] = {}
    for security_id, flags in series.items():
        for item in flags:
            if item["ret"] is None:
                continue
            by_date.setdefault(item["date"], []).append(item["ret"])
    for security_id, flags in series.items():
        for item in flags:
            if item["ret"] is None:
                continue
            best = top_by_date.get(item["date"])
            if best is None:
                top_by_date[item["date"]] = security_id
            else:
                best_ret = next((x["ret"] for x in series[best]
                                 if x["date"] == item["date"]), None)
                if best_ret is not None and item["ret"] > best_ret:
                    top_by_date[item["date"]] = security_id
    return by_date, top_by_date


def analyze_board(
    board_id: str,
    board_name: str,
    members: Iterable[str],
    bars_by_sid: Mapping[str, Sequence[Bar]],
    *,
    names: Mapping[str, str] | None = None,
    as_of: str,
    lookback: int = 20,
    first_limit_lookback: int = 20,
    first_dates: Mapping[str, str] | None = None,
    ex_rights: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Compute per-stock metrics and board-level strength for one board."""
    names = names or {}
    first_dates = first_dates or {}
    member_list = sorted({security_id for security_id in members if security_id})
    series: dict[str, list[dict[str, Any]]] = {}
    metrics: dict[str, dict[str, Any]] = {}
    for security_id in member_list:
        bars = [bar for bar in bars_by_sid.get(security_id, []) if bar.date <= as_of]
        if len(bars) < 2:
            continue
        ratio = limit_ratio(security_id, names.get(security_id))
        series[security_id] = _limit_flags(bars, ratio, security_id, ex_rights)
        item = stock_metrics(security_id, bars, name=names.get(security_id),
                             as_of=as_of, lookback=lookback, ex_rights=ex_rights)
        if item is not None:
            item["flag_series"] = series[security_id]
            metrics[security_id] = item

    by_date, top_by_date = _board_daily_maps(series)
    first_rank = _first_limit_rank(series, first_limit_lookback)
    dates = sorted(by_date)
    for security_id, item in metrics.items():
        top1_days = sum(1 for date in dates if top_by_date.get(date) == security_id)
        board_down = [date for date in dates if (median(by_date[date]) or 0) < 0]
        anti = sum(1 for date in board_down
                   if next((x["ret"] for x in series[security_id]
                            if x["date"] == date), None) is not None
                   and next(x["ret"] for x in series[security_id]
                            if x["date"] == date) > 0)
        item["top1_days"] = top1_days
        item["top1_ratio"] = safe_div(top1_days, len(dates)) or 0.0
        item["anti_drop"] = safe_div(anti, len(board_down)) if board_down else None
        item["first_limit_rank"] = first_rank.get(security_id)
        item["listed_bars_proxy"] = item["bars"]
        first_date = first_dates.get(security_id)
        if first_date:
            try:
                item["listed_days"] = (date.fromisoformat(as_of)
                                       - date.fromisoformat(str(first_date)[:10])).days
            except ValueError:
                item["listed_days"] = None
        else:
            item["listed_days"] = None

    return {
        "board_id": board_id,
        "board_name": board_name,
        "members": member_list,
        "metrics": metrics,
        "dates": dates,
        "board_median_ret_by_date": {date: median(values) for date, values in by_date.items()},
        "board_top_by_date": top_by_date,
    }


def board_strength(analysis: dict[str, Any]) -> dict[str, Any]:
    metrics = analysis.get("metrics", {})
    rets = [item["ret"] for item in metrics.values() if item.get("ret") is not None]
    amounts = [item["amount"] for item in metrics.values() if item.get("amount")]
    limit_up = sum(1 for item in metrics.values() if item.get("limit_up"))
    return {
        "board_id": analysis["board_id"],
        "board_name": analysis["board_name"],
        "member_count": len(metrics),
        "limit_up_count": limit_up,
        "median_ret": median(rets),
        "top_gain": max(rets) if rets else None,
        "sum_amount": sum(amounts) if amounts else 0.0,
    }


def _clip(value: Optional[float], low: float, high: float) -> float:
    if value is None:
        return 0.0
    return max(low, min(high, value))


def score_candidates(
    analysis: dict[str, Any],
    *,
    weights: Mapping[str, float] | None = None,
    max_candidates: int = 200,
) -> list[dict[str, Any]]:
    """Score D1–D13 inside one board and return ranked candidates."""
    metrics = analysis.get("metrics", {})
    if not metrics:
        return []
    rets = [item["ret"] for item in metrics.values() if item.get("ret") is not None]
    med = median(rets)
    amounts = [math.log(max(item["amount"], 1.0)) for item in metrics.values()]
    closes = [item["close"] for item in metrics.values()]
    weights = {
        "D1": 0.26, "D2": 0.16, "D3": 0.10, "D4": 0.10, "D5": 0.08,
        "D7": 0.06, "D8": 0.05, "D9": 0.05, "D10": 0.04,
        "D11": 0.04, "D12": 0.02, "D13": 0.04,
        **(weights or {}),
    }
    ranked: list[dict[str, Any]] = []
    for security_id, item in metrics.items():
        ret = item.get("ret")
        amount = item.get("amount") or 0.0
        d1 = 1.0 if item.get("limit_up") else 0.0
        d2 = percentile_rank(ret, rets) if ret is not None else 0.0
        d3 = 1.0 if ret is not None and ret == max(rets) else 0.0
        d4 = min(item.get("consec_limit") or 0, 5) / 5.0
        d5 = percentile_rank(math.log(max(amount, 1.0)), amounts) or 0.0
        d7 = item.get("top1_ratio") or 0.0
        d8 = _clip((ret - med) if ret is not None and med is not None else None, -0.10, 0.10)
        d8 = (d8 + 0.10) / 0.20
        d9 = item.get("anti_drop")
        d9 = 0.5 if d9 is None else d9
        d10 = percentile_rank(-math.log(max(item["close"], 1.0)),
                              [-math.log(max(x, 1.0)) for x in closes]) or 0.0
        listed_days = item.get("listed_days")
        d11 = 1.0 if listed_days is not None and listed_days <= 60 else 0.0
        d12 = min(len(metrics), 100) / 100.0
        rank = item.get("first_limit_rank")
        limit_members = sum(1 for value in metrics.values()
                            if value.get("first_limit_rank") is not None)
        d13 = 0.0
        if rank is not None:
            d13 = (1.0 if limit_members <= 1
                   else 1.0 - (rank - 1) / (limit_members - 1))
        score = (weights["D1"] * d1 + weights["D2"] * (d2 or 0.0)
                 + weights["D3"] * d3 + weights["D4"] * d4
                 + weights["D5"] * d5 + weights["D7"] * d7
                 + weights["D8"] * d8 + weights["D9"] * d9
                 + weights["D10"] * d10 + weights["D11"] * d11
                 + weights["D12"] * d12 + weights["D13"] * d13)
        ranked.append({
            "security_id": security_id,
            "name": item.get("name"),
            "board_id": analysis["board_id"],
            "board_name": analysis["board_name"],
            "score": round(score, 6),
            "stage": "leader" if d1 and d3 else "candidate",
            "metrics": {
                "close": item.get("close"),
                "ret": ret,
                "limit_up": bool(item.get("limit_up")),
                "consec_limit": item.get("consec_limit") or 0,
                "amount": amount,
                "amount_ma20": item.get("amount_ma20"),
                "top1_days": item.get("top1_days"),
                "top1_ratio": item.get("top1_ratio"),
                "anti_drop": item.get("anti_drop"),
                "first_limit_rank": rank,
                "listed_days": listed_days,
                "listed_bars_proxy": item.get("listed_bars_proxy"),
            },
            "evidence": {
                "D1_limit_up": d1,
                "D2_return_rank": d2,
                "D3_board_top1": d3,
                "D4_consec_limit": d4,
                "D5_amount_rank": d5,
                "D7_leadership_persistence": d7,
                "D8_excess_return": d8,
                "D9_anti_drop": d9,
                "D10_low_price": d10,
                "D11_new_listing": d11,
                "D11_basis": "listed_days" if listed_days is not None else "unavailable",
                "D12_board_size": d12,
                "D13_first_limit": d13,
                "board_median_ret": med,
                "weights": dict(weights),
            },
        })
    ranked.sort(key=lambda item: (-item["score"], item["security_id"]))
    return ranked[:max_candidates]
