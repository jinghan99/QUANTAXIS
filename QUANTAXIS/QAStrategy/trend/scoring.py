"""Cross-sectional ranking, EMA smoothing and strong-trend hysteresis."""
from __future__ import annotations

from typing import Mapping, Sequence

from QUANTAXIS.QAIndicator.trend.factors import (ema_next, percent_ranks,
                                                 winsorize)

from .params import TrendProfile

STRONG_TAG = "强趋势入选"
WATCH_TAG = "临界观察"


def _rounded(value, digits: int):
    if value is None:
        return None
    return round(float(value), digits)


def score_pool(rows: Sequence[Mapping],
               profile: TrendProfile,
               previous_scores: Mapping[str, Mapping] | None = None,
               use_history: bool = False) -> list[dict]:
    """Rank one filtered pool and attach composite scores and tags.

    ``rows`` must already contain ``f1``, ``f2``, ``f3``, ``slope_annual``,
    ``r2``, ``er``, ``ma_score``, ``ma20`` and ``close``.
    """
    items = [dict(row) for row in rows]
    if not items:
        return []

    f1 = winsorize([float(item["f1"]) for item in items],
                   profile.winsor_low, profile.winsor_high)
    f2 = winsorize([float(item["f2"]) for item in items],
                   profile.winsor_low, profile.winsor_high)
    rank1 = percent_ranks(f1)
    rank2 = percent_ranks(f2)

    previous = previous_scores or {}
    for index, item in enumerate(items):
        raw_score = 100.0 * (
            profile.weight_f1 * rank1[index]
            + profile.weight_f2 * rank2[index]
            + profile.weight_f3 * float(item["f3"])
        )
        previous_row = previous.get(item["security_id"]) if use_history else None
        previous_ema = (previous_row or {}).get("ema3_score")
        ema = ema_next(
            float(previous_ema) if previous_ema is not None else None,
            raw_score, profile.ema_alpha,
        )
        was_strong = bool((previous_row or {}).get("in_strong_list"))
        close = float(item.get("close") or 0.0)
        ma20 = item.get("ma20")
        above_ma20 = ma20 is not None and close > float(ma20)
        entry = (
            ema >= profile.entry_score
            and float(item.get("slope_annual") or 0.0) > 0
            and float(item.get("r2") or 0.0) >= profile.strong_r2
            and above_ma20
        )
        stay = bool(was_strong and ema >= profile.exit_score and above_ma20)
        in_strong = entry or stay

        tags: list[str] = []
        ma_score = float(item.get("ma_score") or 0.0)
        if ma_score >= 1.0:
            tags.append("均线多头(4/4)")
        elif ma_score >= 0.75:
            tags.append("均线偏多(3/4)")
        if float(item.get("er") or 0.0) >= profile.er_high:
            tags.append(f"高平滑度(ER≥{profile.er_high:.2f})")
        if float(item.get("r2") or 0.0) >= 0.8:
            tags.append("稳步上行(R²≥0.8)")
        if in_strong:
            tags.append(STRONG_TAG)
        elif profile.exit_score <= ema < profile.entry_score:
            tags.append(WATCH_TAG)
        if entry and not was_strong:
            tags.append("新进榜")
        elif stay and was_strong:
            tags.append("连续在榜")

        item.update({
            "raw_score": _rounded(raw_score, 2),
            "ema3_score": _rounded(ema, 2),
            "trend_score": _rounded(ema, 2),
            "f1_rank": _rounded(rank1[index], 6),
            "f2_rank": _rounded(rank2[index], 6),
            "f1_winsor": _rounded(f1[index], 6),
            "f2_winsor": _rounded(f2[index], 6),
            "strong": bool(in_strong),
            "strong_entry": bool(entry and not was_strong),
            "in_strong_list": bool(in_strong),
            "tags": tags,
            "f1": _rounded(item.get("f1"), 6),
            "f2": _rounded(item.get("f2"), 6),
            "f3": _rounded(item.get("f3"), 6),
            "slope_annual": _rounded(item.get("slope_annual"), 6),
            "slope_annual_raw": _rounded(item.get("slope_annual_raw"), 6),
            "r2": _rounded(item.get("r2"), 6),
            "er": _rounded(item.get("er"), 6),
            "ma_score": _rounded(ma_score, 4),
            "ma5": _rounded(item.get("ma5"), 6),
            "ma10": _rounded(item.get("ma10"), 6),
            "ma20": _rounded(item.get("ma20"), 6),
            "ma60": _rounded(item.get("ma60"), 6),
            "close": _rounded(close, 4),
            "amount20": _rounded(item.get("amount20"), 2),
        })

    items.sort(key=lambda row: (-float(row["trend_score"]),
                                -float(row["r2"] or 0.0),
                                row["security_id"]))
    for rank, item in enumerate(items, 1):
        item["rank"] = rank
    return items


def add_sync_tag(launch_rows: Sequence[Mapping],
                 long_rows: Sequence[Mapping]) -> None:
    """Mark launch rows that also appear in the long strong-trend list."""
    strong = {row["security_id"] for row in long_rows if row.get("in_strong_list")}
    for row in launch_rows:
        if row["security_id"] in strong:
            tags = list(row.get("tags") or [])
            if "中期趋势同步" not in tags:
                tags.append("中期趋势同步")
            row["tags"] = tags
