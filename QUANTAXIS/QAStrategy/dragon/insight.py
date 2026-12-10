"""Four-panel insight for a dragon security.

Panels (fixed by ``AGENTS.md`` §7.3): today's alerts, event details, single-stock
cash backtest, and forward-return probabilities for 1/3/5/10/20 sessions.

Pure calculation: input bars are completed daily bars up to ``as_of``; no
database reads, no writes. Probabilities are descriptive historical frequencies,
not out-of-sample validated forecasts.
"""
from __future__ import annotations

import hashlib
from typing import Any, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAIndicator.dragon.limits import is_limit_up, limit_ratio
from QUANTAXIS.QAIndicator.dragon.series import sma, wilson_interval
from QUANTAXIS.QAIndicator.dragon.tops import top_signals
from QUANTAXIS.QAIndicator.dragon.waves import second_wave
from .backtest import run_backtest
from .contracts import DragonUnavailable
from .parameters import DragonParameters

__all__ = ["build_insight"]


def _event_id(*parts: Any) -> str:
    payload = "|".join(str(part) for part in parts)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _event(event_date: str, event_type: str, stage: str, price: float,
           reason: str, evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": _event_id(event_type, event_date, reason),
        "event_date": event_date,
        "event_type": event_type,
        "stage": stage,
        "direction": "bullish" if event_type in
                     ("limit_up", "second_wave_breakout", "second_wave_ignition") else "bearish",
        "price": round(price, 4),
        "reason": reason,
        "evidence": evidence,
    }


def _forward_stats(bars: Sequence[Bar], indices: Sequence[int], horizon: int,
                   threshold: float = 0.0) -> dict[str, Any]:
    samples = 0
    wins = 0
    returns: list[float] = []
    for index in indices:
        if index + horizon >= len(bars):
            continue
        base = bars[index].close
        if base <= 0:
            continue
        value = bars[index + horizon].close / base - 1
        returns.append(value)
        samples += 1
        wins += 1 if value > threshold else 0
    return {
        "samples": samples,
        "wins": wins,
        "probability": round(wins / samples, 6) if samples else None,
        "mean_return": round(sum(returns) / len(returns), 6) if returns else None,
        "interval": wilson_interval(wins, samples) if samples else None,
    }


def build_insight(
    security_id: str,
    bars: Sequence[Bar],
    *,
    name: Optional[str] = None,
    board_name: Optional[str] = None,
    as_of: Optional[str] = None,
    parameters: Optional[DragonParameters] = None,
    buy_dates: Optional[Sequence[str]] = None,
    sell_dates: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    params = parameters or DragonParameters()
    ordered = sorted([bar for bar in bars if as_of is None or bar.date <= as_of],
                     key=lambda item: item.date)
    if len(ordered) < max(params.min_history_bars, 3):
        raise DragonUnavailable(f"日线仅 {len(ordered)} 根，至少需要 {params.min_history_bars} 根")
    last_date = ordered[-1].date
    ratio = limit_ratio(security_id, name)
    closes = [bar.close for bar in ordered]
    ma20 = sma(closes, 20)
    events: list[dict[str, Any]] = []
    buy_indices: list[int] = []
    sell_indices: list[int] = []
    consec = 0

    for index, bar in enumerate(ordered):
        if index == 0:
            continue
        previous = ordered[index - 1]
        limit_up = is_limit_up(bar, previous.close, ratio)
        consec = consec + 1 if limit_up else 0
        if limit_up:
            events.append(_event(bar.date, "limit_up", "leader", bar.close,
                                 "收盘涨停", {"consecutive": consec}))
            if ma20[index] is not None and bar.close > ma20[index]:
                buy_indices.append(index)
        prefix = ordered[:index + 1]
        tops = top_signals(prefix, lookback=params.top_lookback)
        if tops.get("hard_signals") or (
                tops.get("risk_score") is not None
                and tops["risk_score"] >= params.top_risk_threshold):
            events.append(_event(bar.date, "top_risk", "top_risk", bar.close,
                                 "顶部风险信号", {"signals": tops.get("signals")}))
            sell_indices.append(index)
        waves = second_wave(prefix, security_id, name=name,
                            lookback=params.wave_lookback,
                            min_gain=params.second_wave_min_gain,
                            retrace_low=params.second_wave_retrace_low,
                            retrace_high=params.second_wave_retrace_high,
                            require_volume=params.second_wave_require_volume)
        if waves.get("state") == "breakout":
            events.append(_event(bar.date, "second_wave_breakout", "second_wave_triggered",
                                 bar.close, "突破 A 浪高点", {"A": waves.get("A")}))
            buy_indices.append(index)
        elif waves.get("state") == "triggered":
            events.append(_event(bar.date, "second_wave_ignition", "second_wave_triggered",
                                 bar.close, "洗盘区点火", {"factors": waves.get("factors")}))
            buy_indices.append(index)

    generic_buy = sorted(set(buy_indices))
    generic_sell = sorted(set(sell_indices))
    index_by_date = {bar.date: index for index, bar in enumerate(ordered)}
    if buy_dates is not None:
        buy_indices = sorted({index_by_date[day] for day in buy_dates
                              if day in index_by_date})
    else:
        buy_indices = generic_buy
    if sell_dates is not None:
        sell_indices = sorted({index_by_date[day] for day in sell_dates
                               if day in index_by_date})
    else:
        sell_indices = generic_sell
    signal_basis = "dragon_events" if buy_dates is not None else "generic_limit_up"
    signals = [{"date": ordered[index].date, "kind": "buy",
                "reason": "dragon_event" if buy_dates is not None else "leader_or_wave"}
               for index in buy_indices]
    signals += [{"date": ordered[index].date, "kind": "sell", "reason": "top_risk"}
                for index in sell_indices]
    backtest = run_backtest(security_id, ordered, signals, name=name, params=params)

    horizon_rows: dict[str, dict[str, Any]] = {}
    baseline_rows: dict[str, dict[str, Any]] = {}
    all_indices = list(range(len(ordered)))
    for horizon in params.horizons:
        signal_stats = _forward_stats(ordered, buy_indices, horizon)
        baseline = _forward_stats(ordered, all_indices, horizon)
        if signal_stats["samples"] < params.min_condition_samples:
            horizon_rows[str(horizon)] = {
                **baseline, "horizon": horizon, "basis": "baseline",
                "degraded": True, "signal_stats": signal_stats,
                "basis_fallback": "样本不足，展示全样本基准",
            }
        else:
            horizon_rows[str(horizon)] = {
                **signal_stats, "horizon": horizon, "basis": "signal",
                "degraded": False,
            }
        baseline_rows[str(horizon)] = baseline
    probability = {
        "as_of": last_date,
        "signal": {"kind": "dragon_event" if buy_dates is not None else "limit_up_or_wave",
                   "direction": "bullish", "confirmed_on": last_date},
        "signal_basis": signal_basis,
        "horizons": horizon_rows,
        "baseline": baseline_rows,
        "min_condition_samples": params.min_condition_samples,
        "methodology": [
            "只统计决策日之后已走完 horizon 的历史样本；不把未走完的样本计入",
            "信号样本不足时展示全样本基准，并在 signal_stats 保留原信号统计",
            "概率为样本内历史频率，未做样本外验证，不构成收益承诺",
        ],
    }

    recent_events = [event for event in events
                     if event["event_date"] >= ordered[max(0, len(ordered) - 5)].date]
    alerts = {
        "as_of": last_date,
        "items": recent_events,
        "note": (f"数据日 {last_date} 无新事件提醒" if not recent_events
                 else f"数据日 {last_date} 最近 5 根 K 线内有 {len(recent_events)} 条事件"),
    }

    return {
        "status": "available",
        "strategy_id": "dragon",
        "security_id": security_id,
        "name": name,
        "board_name": board_name,
        "as_of": last_date,
        "signal_basis": signal_basis,
        "alerts": alerts,
        "events": {"items": list(reversed(events[-300:])), "count": len(events)},
        "backtest": backtest.to_dict(),
        "probability": probability,
        "unavailable": [
            {"field": "turnover", "label": "换手率", "reason": "缺少流通股本口径"},
            {"field": "intraday_top", "label": "分时顶部信号", "reason": "当前未采集分时快照"},
            {"field": "news", "label": "资讯刺激", "reason": "当前无资讯源"},
        ],
        "methodology": [
            "单股回测：t 收盘信号→t+1 开盘成交，T+1，涨停不买/跌停不卖，计费用与滑点",
            "信号口径：传入 run_id 时使用龙头事件；否则退回涨停/第二春通用信号并标注 signal_basis",
            "事件由涨停、顶部风险、第二春突破/点火构成；均在决策日已知",
            "概率为 1/3/5/10/20 日历史频率，含样本量与 Wilson 95% 区间",
        ],
    }
