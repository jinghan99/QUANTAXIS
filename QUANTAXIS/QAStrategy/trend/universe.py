"""Universe filters for the trend ranking boards.

All rules are evaluated before cross-sectional ranking so excluded securities
never pollute percentile distributions. The function is pure and does not read
MongoDB; the reader supplies canonical metadata, bars and the trading calendar.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import date
from typing import Mapping, Sequence

from .params import TrendProfile

EPS_VOLUME = 1e-30
EPS_PRICE = 0.001

REASON_LABELS = {
    "no_metadata": "缺少快照元数据",
    "canonical_unavailable": "前复权快照不可用",
    "stale": "行情未更新",
    "listing": "上市不足 120 个交易日",
    "st": "ST/退市整理",
    "no_current_bar": "当日无行情",
    "suspended_today": "当日停牌",
    "insufficient_bars": "历史 K 线不足",
    "invalid_price": "价格无效",
    "data_gap": "数据缺口超限",
    "suspension": "停牌天数超限",
    "liquidity_sample": "成交额样本不足",
    "liquidity": "流动性不足",
    "one_word": "一字板频繁",
    "factor1_insufficient": "因子 1 有效日不足",
    "factor2_insufficient": "因子 2 数据不足",
    "factor3_insufficient": "因子 3 均线数据不足",
}


def board_of(market: str, code: str) -> str:
    if market == "BJ":
        return "bj"
    if code.startswith(("688", "689")):
        return "kcb"
    if code.startswith(("300", "301")):
        return "cyb"
    if market == "SH":
        return "sh"
    return "sz"


def limit_ratio(market: str, code: str, name: str = "") -> float:
    """A-share daily price-limit ratio; mirrors the desk market rule."""
    upper = (name or "").upper()
    if market == "BJ":
        return 0.30
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    if "ST" in upper:
        return 0.05
    return 0.10


def _window_dates(calendar_days: Sequence[str], as_of: str,
                  window: int) -> list[str]:
    eligible = [day for day in calendar_days if day <= as_of]
    return list(eligible[-window:]) if window > 0 else []


def _listing_days(calendar_days: Sequence[str], first_date: str | None) -> int:
    if not first_date:
        return 0
    index = bisect_left(calendar_days, first_date)
    return max(0, len(calendar_days) - index)


def filter_security(summary: Mapping | None,
                    bars: Sequence[Mapping],
                    calendar_days: Sequence[str],
                    profile: TrendProfile,
                    as_of: str) -> tuple[bool, str | None, dict]:
    """Return ``(eligible, reason, details)`` for one security."""
    details: dict = {
        "listing_days": 0,
        "suspended_days": 0,
        "gap_days": 0,
        "one_word_days": 0,
        "amount20": None,
        "last_close": None,
    }
    if not summary:
        return False, "no_metadata", details
    if summary.get("status") != "completed":
        return False, "canonical_unavailable", details
    if not summary.get("last_date") or summary["last_date"] < as_of:
        return False, "stale", details

    ordered_calendar = sorted(set(day for day in calendar_days if day <= as_of))
    listing_days = _listing_days(ordered_calendar, summary.get("first_date"))
    details["listing_days"] = listing_days
    if listing_days < profile.listing_min_days:
        return False, "listing", details

    name = str(summary.get("name") or "")
    upper_name = name.upper()
    if "ST" in upper_name or "退" in name:
        return False, "st", details

    ordered_bars = sorted(
        (bar for bar in bars if bar.get("date") and bar["date"] <= as_of),
        key=lambda bar: bar["date"],
    )
    if not ordered_bars:
        return False, "insufficient_bars", details
    if len(ordered_bars) < profile.min_bars:
        return False, "insufficient_bars", details

    last = ordered_bars[-1]
    if last["date"] != as_of:
        return False, "no_current_bar", details
    if float(last.get("vol") or 0.0) < EPS_VOLUME:
        return False, "suspended_today", details
    if any(float(bar.get("close") or 0.0) <= 0 for bar in ordered_bars[-profile.min_bars:]):
        return False, "invalid_price", details
    details["last_close"] = float(last["close"])

    by_date = {bar["date"]: bar for bar in ordered_bars}
    window_dates = _window_dates(ordered_calendar, as_of,
                                 profile.suspension_window)
    gap_days = [day for day in window_dates if day not in by_date]
    suspended_days = [
        day for day in window_dates
        if day in by_date and float(by_date[day].get("vol") or 0.0) < EPS_VOLUME
    ]
    details["gap_days"] = len(gap_days)
    details["suspended_days"] = len(suspended_days)
    if len(gap_days) > profile.suspension_limit:
        return False, "data_gap", details
    if len(suspended_days) > profile.suspension_limit:
        return False, "suspension", details

    recent_amounts = [
        float(bar.get("amount") or 0.0)
        for bar in ordered_bars[-profile.liquidity_window:]
    ]
    if len(recent_amounts) < profile.liquidity_min_obs:
        return False, "liquidity_sample", details
    amount20 = sum(recent_amounts) / len(recent_amounts)
    details["amount20"] = amount20
    if amount20 < profile.liquidity_min_amount:
        return False, "liquidity", details

    market = str(summary.get("market") or "")
    code = str(summary.get("code") or "")
    ratio = limit_ratio(market, code, name)
    one_word_dates = set(_window_dates(ordered_calendar, as_of,
                                       profile.one_word_window))
    one_word_days = 0
    for index in range(1, len(ordered_bars)):
        bar = ordered_bars[index]
        if bar["date"] not in one_word_dates:
            continue
        previous = ordered_bars[index - 1]
        previous_close = float(previous.get("close") or 0.0)
        if previous_close <= 0:
            continue
        high = float(bar.get("high") or 0.0)
        low = float(bar.get("low") or 0.0)
        close = float(bar.get("close") or 0.0)
        if (high - low <= EPS_PRICE
                and close >= previous_close * (1.0 + ratio) - EPS_PRICE):
            one_word_days += 1
    details["one_word_days"] = one_word_days
    if one_word_days >= profile.one_word_limit:
        return False, "one_word", details

    details["board"] = board_of(market, code)
    return True, None, details


def is_bj(market: str) -> bool:
    return market == "BJ"


def previous_trading_day(calendar_days: Sequence[str], as_of: str) -> str | None:
    eligible = sorted(day for day in calendar_days if day < as_of)
    if eligible:
        return eligible[-1]
    try:
        probe = date.fromisoformat(as_of)
    except ValueError:
        return None
    probe = date.fromordinal(probe.toordinal() - 1)
    while probe.weekday() >= 5:
        probe = date.fromordinal(probe.toordinal() - 1)
    return probe.isoformat()
