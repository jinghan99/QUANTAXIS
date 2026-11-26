"""缠论洞察：事件、今日提醒、单股资金回测与后续涨跌概率。

纯计算层：输入已完成的日线 ``RawBar`` 与 ``ChanResult``，不读数据库、不写文件。
统计口径：

- 事件来自已确认/待确认的 B1/B2/B3/S1/S2/S3 买卖点；
- 提醒只看数据日当天的新确认/近期待确认信号，以及回测持仓的失效/移动止损；
- 概率只使用 ``dt_confirm`` 之后已完整走完 horizon 的历史信号，采用
  “同类型信号 → 同方向信号 → 全样本基准”的固定降级顺序，不做样本外挑选；
- 资金回测复用 :func:`QUANTAXIS.QAStrategy.chan.backtest.run_backtest`，
  逐笔台账复用 :func:`QUANTAXIS.QAStrategy.chan.audit.audit_backtest`。
"""
from __future__ import annotations

import math
from datetime import date, datetime
from statistics import mean, median
from typing import Any, Dict, List, Optional, Sequence

from ...QAIndicator.chan.engine import ChanResult
from ...QAIndicator.chan.observe import OBSERVATION_VERSION, observation_hash
from .audit import audit_backtest
from .backtest import StrategyConfig, run_backtest

__all__ = [
    "HORIZONS",
    "MIN_BARS",
    "InsightUnavailable",
    "build_alerts",
    "build_events",
    "build_insight",
    "horizon_probabilities",
    "single_stock_backtest",
]

HORIZONS = (1, 3, 5, 10, 20)
MIN_BARS = 120
MIN_CONDITION_SAMPLES = 20
BUY_TYPES = ("B1", "B2", "B3")
SELL_TYPES = ("S1", "S2", "S3")
STOP_MODES = ("trailing", "signal", "none")


class InsightUnavailable(RuntimeError):
    """历史行情不足以计算缠论洞察。"""


def _safe(value: Any) -> Any:
    """递归转成 JSON 可序列化值；不改变数值语义。"""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return value


def _index_map(bars: Sequence[Any]) -> Dict[Any, int]:
    return {bar.dt: index for index, bar in enumerate(bars)}


def _date_text(value: Optional[datetime]) -> Optional[str]:
    return None if value is None else value.date().isoformat()


def _signal_direction(signal: Any) -> str:
    return "bullish" if getattr(signal, "direction", 0) > 0 else "bearish"


def _signal_status(signal: Any, last_dt: datetime) -> str:
    # 引擎已按收盘价判定失效，或超过有效期：都不得再显示为“已确认”。
    engine_status = getattr(signal, "status", None)
    if engine_status in ("invalidated", "expired"):
        return engine_status
    confirmed = getattr(signal, "dt_confirm", None)
    return "confirmed" if confirmed is not None and confirmed <= last_dt else "pending"


def build_events(
    result: ChanResult,
    bars: Sequence[Any],
    start: Optional[str] = None,
    limit: int = 300,
) -> List[dict]:
    """把买卖点转成可展示的事件列表（含确认日、失效价与证据）。"""
    if not bars:
        return []
    last_dt = bars[-1].dt
    items: List[dict] = []
    for signal in result.signals:
        observed = _date_text(getattr(signal, "dt", None))
        confirmed = _date_text(getattr(signal, "dt_confirm", None))
        if start and (observed or "") < start and (confirmed or "") < start:
            continue
        items.append({
            "event_id": getattr(signal, "uid", ""),
            "kind": getattr(signal, "type", ""),
            "direction": _signal_direction(signal),
            "observed_on": observed,
            "confirmed_on": confirmed,
            "status": _signal_status(signal, last_dt),
            "signal_status": getattr(signal, "status", None),
            "price_trigger": round(float(getattr(signal, "price_trigger", 0.0)), 4),
            "price_invalidate": round(float(getattr(signal, "price_invalidate", 0.0)), 4),
            "strength": round(float(getattr(signal, "strength", 0.0)), 6),
            "grade": getattr(signal, "grade", ""),
            "evidence": _safe(getattr(signal, "evidence", {}) or {}),
        })
    items.sort(key=lambda item: (item["observed_on"] or "", item["event_id"]))
    return items[-limit:]


def _alert(
    kind: str,
    severity: str,
    direction: str,
    observed_on: Optional[str],
    message: str,
    action: str = "",
    **extra: Any,
) -> dict:
    return {
        "alert_id": f"{kind}:{extra.get('event_id') or observed_on or ''}",
        "kind": kind,
        "severity": severity,
        "direction": direction,
        "observed_on": observed_on,
        "message": message,
        "action": action,
        **extra,
    }


def build_alerts(
    result: ChanResult,
    bars: Sequence[Any],
    events: Sequence[dict],
    backtest: Optional[dict] = None,
    trail_pct: float = 0.08,
    lookback_bars: int = 5,
) -> dict:
    """数据日当天的事件提醒；没有时明确返回空列表，不补造。"""
    if not bars:
        return {"as_of": None, "is_today": False, "items": [],
                "summary": "没有可用行情，无法生成提醒", "notes": []}
    last_bar = bars[-1]
    last_dt = last_bar.dt
    as_of = last_dt.date().isoformat()
    index_by_dt = _index_map(bars)
    last_index = len(bars) - 1
    items: List[dict] = []

    for event in events:
        if event.get("confirmed_on") == as_of and event.get("status") == "confirmed":
            is_buy = event.get("kind", "").startswith("B")
            items.append(_alert(
                "confirmed_buy" if is_buy else "confirmed_sell",
                "info" if is_buy else "critical",
                event.get("direction", "bullish"),
                as_of,
                f"数据日确认{event.get('kind')} "
                f"（{'看多' if is_buy else '看空'}），"
                f"触发价 {event.get('price_trigger')}，失效价 {event.get('price_invalidate')}",
                "下一交易日开盘按策略执行；先核对失效价与仓位约束。"
                if is_buy else "持仓者下一交易日开盘按策略减仓/退出。",
                event_id=event.get("event_id"),
                price_trigger=event.get("price_trigger"),
                price_invalidate=event.get("price_invalidate"),
            ))

    for event in events:
        if event.get("status") != "pending":
            continue
        observed = event.get("observed_on")
        if not observed:
            continue
        try:
            observed_index = index_by_dt.get(
                datetime.fromisoformat(observed), -1)
        except ValueError:
            continue
        if observed_index < 0 or last_index - observed_index > lookback_bars:
            continue
        is_buy = event.get("kind", "").startswith("B")
        items.append(_alert(
            "pending_buy" if is_buy else "pending_sell",
            "warning",
            event.get("direction", "bullish"),
            observed,
            f"{event.get('kind')} 待确认（{'看多' if is_buy else '看空'}），"
            f"观察日 {observed}，触发价 {event.get('price_trigger')}，"
            f"失效价 {event.get('price_invalidate')}",
            "等待后续 K 线确认；确认前不作为成交依据。",
            event_id=event.get("event_id"),
            price_trigger=event.get("price_trigger"),
            price_invalidate=event.get("price_invalidate"),
        ))

    open_position = (backtest or {}).get("open_position") if backtest else None
    if open_position:
        entry_dt = open_position.get("entry_dt")
        try:
            entry_index = index_by_dt.get(datetime.fromisoformat(str(entry_dt)), -1)
        except ValueError:
            entry_index = -1
        entry_price = float(open_position.get("entry_price") or 0.0)
        shares = int(open_position.get("entry_shares") or 0)
        close = float(last_bar.close)
        if entry_index >= 0:
            peak = max(float(bar.close) for bar in bars[entry_index:])
            stop_price = peak * (1 - trail_pct)
            if close < stop_price:
                items.append(_alert(
                    "trailing_stop",
                    "critical",
                    "bearish",
                    as_of,
                    f"持仓收盘 {close:.3f} 低于移动止损阈值 {stop_price:.3f}"
                    f"（峰值 {peak:.3f}，回撤 {trail_pct:.0%}）",
                    "下一交易日开盘按策略卖出；若跌停无法成交则顺延。",
                    price_trigger=round(stop_price, 4),
                    price_invalidate=round(stop_price, 4),
                ))
        signal = next(
            (item for item in result.signals
             if getattr(item, "uid", "") == open_position.get("signal_uid")),
            None,
        )
        invalidate = float(getattr(signal, "price_invalidate", 0.0) or 0.0)
        if invalidate > 0 and close < invalidate:
            items.append(_alert(
                "invalidation_break",
                "critical",
                "bearish",
                as_of,
                f"持仓收盘 {close:.3f} 跌破买入信号失效价 {invalidate:.3f}"
                f"（{shares} 股，成本 {entry_price:.3f}）",
                "下一交易日开盘按策略卖出；失效价不是保证成交价。",
                price_trigger=round(invalidate, 4),
                price_invalidate=round(invalidate, 4),
            ))

    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda item: (severity_rank.get(item["severity"], 9),
                                 item.get("observed_on") or ""))
    is_today = last_dt.date() == date.today()
    notes: List[str] = []
    if not is_today:
        notes.append(f"最新已完成日线为 {as_of}，提醒按该数据日生成。")
    if not items:
        summary = f"数据日 {as_of} 无新事件提醒"
    else:
        summary = f"数据日 {as_of}：{len(items)} 条提醒"
    return {
        "as_of": as_of,
        "is_today": is_today,
        "items": items,
        "summary": summary,
        "notes": notes,
    }


def _wilson(successes: int, total: int, z: float = 1.96) -> List[float]:
    if total <= 0:
        return [0.0, 1.0]
    ratio = successes / total
    denominator = 1 + z * z / total
    centre = (ratio + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(ratio * (1 - ratio) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def _distribution(values: Sequence[float]) -> dict:
    usable = [value for value in values if value is not None]
    if not usable:
        return {"status": "insufficient_samples", "sample_size": 0}
    ups = sum(1 for value in usable if value > 0)
    downs = sum(1 for value in usable if value < 0)
    flats = len(usable) - ups - downs
    return {
        "status": "available",
        "sample_size": len(usable),
        "up_probability": ups / len(usable),
        "down_probability": downs / len(usable),
        "flat_probability": flats / len(usable),
        "up_interval_95": _wilson(ups, len(usable)),
        "mean_return": mean(usable),
        "median_return": median(usable),
        "best_return": max(usable),
        "worst_return": min(usable),
    }


def _outcome(
    closes: Sequence[float],
    start_index: int,
    horizon: int,
    last_index: int,
) -> Optional[float]:
    if start_index < 0 or start_index + horizon > last_index:
        return None
    start = closes[start_index]
    if start <= 0:
        return None
    return closes[start_index + horizon] / start - 1


def _conditional(
    result: ChanResult,
    closes: Sequence[float],
    signal_type: Optional[str],
    direction: int,
    horizon: int,
    last_index: int,
    index_by_dt: Dict[Any, int],
) -> dict:
    outcomes = []
    sample = 0
    used_indexes: List[int] = []
    for signal in result.signals:
        if signal_type and getattr(signal, "type", "") != signal_type:
            continue
        if int(getattr(signal, "direction", 0)) != direction:
            continue
        confirmed = getattr(signal, "dt_confirm", None)
        if confirmed is None:
            continue
        start_index = index_by_dt.get(confirmed, -1)
        if start_index < 0:
            continue
        sample += 1
        outcome = _outcome(closes, start_index, horizon, last_index)
        if outcome is not None:
            outcomes.append(outcome)
            used_indexes.append(start_index)
    # 有效样本：同一 horizon 内重叠的信号只计一次（按时间顺序贪心去重）
    effective = 0
    last_kept = -10**9
    for index in sorted(used_indexes):
        if index - last_kept >= horizon:
            effective += 1
            last_kept = index
    return {
        "sample_size": sample,
        "effective_sample": effective,
        "values": outcomes,
        **_distribution(outcomes),
    }


def horizon_probabilities(
    result: ChanResult,
    bars: Sequence[Any],
    horizons: Sequence[int] = HORIZONS,
    min_samples: int = MIN_CONDITION_SAMPLES,
) -> dict:
    """按最新确认信号，给出各 horizon 的上涨/下跌/持平历史频率。

    只使用确认日之后完整走完 horizon 的历史信号；最新信号自身的结果不会
    进入统计。没有足够条件样本时按“同类型 → 同方向 → 基准”降级。
    """
    if not bars:
        return {
            "status": "insufficient_samples",
            "as_of": None,
            "signal": None,
            "horizons": {},
            "method": "confirmed_signal_event_frequency",
            "validation_status": "in_sample_descriptive_not_oos",
            "notes": ["没有可用行情，无法计算后续概率。"],
        }
    closes = [float(bar.close) for bar in bars]
    last_index = len(bars) - 1
    index_by_dt = _index_map(bars)
    confirmed_signals = [
        signal for signal in result.signals
        if getattr(signal, "dt_confirm", None) is not None
        and getattr(signal, "dt_confirm") <= bars[-1].dt
    ]
    confirmed_signals.sort(key=lambda signal: (signal.dt_confirm, signal.dt))
    latest = confirmed_signals[-1] if confirmed_signals else None
    horizons_payload: Dict[str, dict] = {}

    for horizon in horizons:
        base_values = [
            _outcome(closes, index, horizon, last_index)
            for index in range(0, max(0, last_index - horizon + 1))
        ]
        base = _distribution([value for value in base_values if value is not None])
        conditional = {"sample_size": 0, "values": []}
        basis = "base_rate"
        if latest is not None:
            by_type = _conditional(
                result, closes, latest.type, latest.direction,
                horizon, last_index, index_by_dt)
            by_direction = _conditional(
                result, closes, None, latest.direction, horizon,
                last_index, index_by_dt)
            if by_type["sample_size"] >= min_samples:
                conditional, basis = by_type, "signal_type"
            elif by_direction["sample_size"] >= min_samples:
                conditional, basis = by_direction, "signal_direction"
        chosen = conditional if basis != "base_rate" else base
        # 条件样本不足时不展示基准百分比，明确标注样本不足（用户 2026-11-14 要求）
        insufficient = basis == "base_rate" and latest is not None
        payload = {
            "horizon": horizon,
            "basis": basis,
            "status": "insufficient_samples" if insufficient else chosen.get("status", "insufficient_samples"),
            "sample_size": (by_direction.get("sample_size", 0) if insufficient
                             else chosen.get("sample_size", 0)),
            "effective_sample": (by_direction.get("effective_sample") if insufficient
                                  else chosen.get("effective_sample")),
            "up_probability": (base.get("up_probability") if insufficient
                                else chosen.get("up_probability")),
            "down_probability": (base.get("down_probability") if insufficient
                                  else chosen.get("down_probability")),
            "flat_probability": (base.get("flat_probability") if insufficient
                                  else chosen.get("flat_probability")),
            "up_interval_95": (base.get("up_interval_95") if insufficient
                                else chosen.get("up_interval_95")),
            "degraded": bool(insufficient),
            "mean_return": chosen.get("mean_return"),
            "median_return": chosen.get("median_return"),
            "base": base,
            "edge": (None if insufficient else
                     (chosen.get("up_probability") - base.get("up_probability")
                      if chosen.get("up_probability") is not None
                      and base.get("up_probability") is not None else None)),
        }
        horizons_payload[str(horizon)] = payload

    available = any(item.get("status") == "available"
                    for item in horizons_payload.values())
    return {
        "status": "available" if available else "insufficient_samples",
        "as_of": bars[-1].dt.date().isoformat(),
        "signal": None if latest is None else {
            "event_id": latest.uid,
            "kind": latest.type,
            "direction": "bullish" if latest.direction > 0 else "bearish",
            "observed_on": latest.dt.date().isoformat(),
            "confirmed_on": latest.dt_confirm.date().isoformat(),
            "price_trigger": round(latest.price_trigger, 4),
            "price_invalidate": round(latest.price_invalidate, 4),
            "strength": round(latest.strength, 6),
            "grade": latest.grade,
        },
        "horizons": horizons_payload,
        "method": "confirmed_signal_event_frequency",
        "validation_status": "in_sample_descriptive_not_oos",
        "notes": [
            "条件概率按确认日收盘到 horizon 后收盘的涨跌方向统计；只统计已走完 horizon 的信号。",
            "条件样本不足时按“同类型 → 同方向 → 全样本基准”降级，并明确标注 basis。",
            "持平定义为收益恰好为 0；该口径未做样本外验证，不构成收益承诺。",
            "最新信号自身的结果不进入统计，避免使用未来数据。",
        ],
    }


def _buy_and_hold(bars: Sequence[Any]) -> dict:
    if not bars:
        return {"total_return": None, "max_drawdown": None}
    peak = close0 = float(bars[0].close)
    worst = 0.0
    for bar in bars:
        close = float(bar.close)
        peak = max(peak, close)
        if peak > 0:
            worst = max(worst, (peak - close) / peak)
    return {
        "total_return": (float(bars[-1].close) / close0 - 1) if close0 > 0 else None,
        "max_drawdown": worst,
    }


def single_stock_backtest(
    result: ChanResult,
    bars: Sequence[Any],
    symbol: str,
    stop_mode: str = "trailing",
    trail_pct: float = 0.08,
    initial_cash: float = 100_000.0,
) -> dict:
    """单股资金回测（只读、内存计算），返回净值、逐笔回合与对账。"""
    if len(bars) < MIN_BARS:
        return {
            "status": "unavailable",
            "errors": [f"回测窗口仅 {len(bars)} 根 K 线，少于 {MIN_BARS} 根"],
            "metrics": None,
            "equity_curve": [],
            "trades": [],
            "open_position": None,
            "benchmark": {"total_return": None, "max_drawdown": None},
            "config": {"initial_cash": initial_cash, "stop_mode": stop_mode,
                       "trail_pct": trail_pct},
        }
    if stop_mode not in STOP_MODES:
        raise ValueError("stop_mode 必须是 trailing / signal / none")
    config = StrategyConfig(
        initial_cash=initial_cash,
        stop_mode=stop_mode,
        trail_pct=trail_pct,
        use_stop_loss=stop_mode != "none",
    )
    backtest = run_backtest(result, config, bars)
    audit = audit_backtest(backtest, bars, result.signals, symbol=symbol)
    trips = [trip.to_dict() for trip in audit.round_trips]
    open_trip = next((trip for trip in audit.round_trips
                      if trip.status == "open"), None)
    equity_curve = [
        {"date": bars[index].dt.date().isoformat(),
         "equity": round(float(value), 2)}
        for index, value in enumerate(backtest.equity[:len(bars)])
    ]
    return {
        "status": "available" if audit.passed else "degraded",
        "errors": list(audit.issues),
        "config": {
            "initial_cash": initial_cash,
            "stop_mode": stop_mode,
            "trail_pct": trail_pct,
            "lot": config.lot,
            "execution": "signal close -> next open, T+1, fees and slippage included",
        },
        "metrics": _safe(audit.reported),
        "equity_curve": equity_curve,
        "trades": trips,
        "open_position": None if open_trip is None else {
            "security_id": open_trip.security_id,
            "signal_uid": open_trip.signal_uid,
            "entry_dt": open_trip.entry_dt.isoformat(sep=" "),
            "entry_price": open_trip.entry_price,
            "entry_shares": open_trip.entry_shares,
            "entry_cost": open_trip.entry_cost,
            "mark_price": open_trip.mark_price,
            "unrealized_pnl": open_trip.unrealized_pnl,
            "holding_days": open_trip.holding_days,
        },
        "benchmark": _buy_and_hold(bars),
        "audit": {
            "passed": audit.passed,
            "checks": audit.checks,
            "issues": audit.issues,
        },
    }


def structure_counts(result, as_of: str) -> dict:
    """截至 ``as_of`` 已确认的结构条数（按各元素**结束日**判断）。

    用于逐根回放的结构裁剪：保证前端只画 ``end <= as_of`` 的笔/线段/中枢，
    不出现“未来结构”。
    """
    def _ok(value) -> bool:
        return value is not None and value.date().isoformat() <= as_of

    return {
        "fx": sum(1 for f in getattr(result, "fxs", []) if _ok(getattr(f, "dt", None))),
        "bi": sum(1 for b in getattr(result, "bis", []) if _ok(getattr(b, "edt", None))),
        "xd": sum(1 for x in getattr(result, "xds", []) if _ok(getattr(x, "edt", None))),
        "zs": sum(
            1 for z in getattr(result, "zs_list", []) if _ok(getattr(z, "edt", None))
        ),
    }


def build_insight(
    history_bars: Sequence[Any],
    query: Dict[str, Any],
    symbol: str,
    as_of: int | None = None,
    pooled: dict | None = None,
) -> dict:
    """构造 ``/chan/insight`` 响应。

    ``as_of``：只使用 ``history_bars[:as_of+1]``（R1 逐根回放用）。截断后
    结构、事件、概率全部按截断序列重算，天然满足 PIT；不传则为全历史。
    """
    from ...QAIndicator.chan.engine import analyze
    from ...QAIndicator.chan.params import ChanParams

    if as_of is not None:
        if not (MIN_BARS - 1 <= as_of < len(history_bars)):
            raise InsightUnavailable(
                f"as_of={as_of} 越界：需在 {MIN_BARS - 1}~{len(history_bars) - 1}")
        history_bars = list(history_bars[: as_of + 1])
    if len(history_bars) < MIN_BARS:
        raise InsightUnavailable(
            f"历史行情仅 {len(history_bars)} 根 K 线，至少需要 {MIN_BARS} 根")
    params = ChanParams(zs_basis=str(query.get("basis") or "bi"))
    result = analyze(list(history_bars), params)
    start = str(query["start"])
    end = str(query["end"])
    window = [bar for bar in history_bars
              if start <= bar.dt.date().isoformat() <= end]
    events = build_events(result, history_bars, start=start)
    backtest = single_stock_backtest(
        result, window, symbol,
        stop_mode=str(query.get("stop_mode") or "trailing"),
        trail_pct=float(query.get("trail_pct") or 0.08),
    )
    alerts = build_alerts(
        result, history_bars, events, backtest,
        trail_pct=float(query.get("trail_pct") or 0.08),
    )
    probability = horizon_probabilities(result, history_bars)
    pooled_reference = None
    pooled_by_horizon = {}
    if pooled:
        from .board import resolve_probability

        latest_signal = next(
            (s for s in reversed(result.signals) if s.dt_confirm is not None), None
        )
        if latest_signal is not None:
            obs = (latest_signal.evidence or {}).get("obs") or {}
            record = {
                "signal_type": latest_signal.type,
                "stage": (obs.get("trend_stage") or {}).get("stage"),
                "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
                "touched": (obs.get("pullback_zero") or {}).get("touched"),
            }
            for key in probability.get("horizons", {}):
                table = pooled.get(key) or pooled.get(int(key)) if isinstance(pooled, dict) else None
                if table:
                    pooled_by_horizon[key] = {
                        **resolve_probability(record, table),
                        "method": "pooled_all_market_bucket",
                    }
            pooled_reference = pooled_by_horizon.get("5")
            for key, ref in pooled_by_horizon.items():
                item = probability["horizons"].get(key)
                if item is not None:
                    item["pooled"] = ref
    status = "available"
    if result.state not in ("available",):
        status = "degraded"
    if backtest["status"] != "available":
        status = "degraded"
    return {
        "status": status,
        "meta": {
            "symbol": symbol,
            "freq": "D",
            "basis": params.zs_basis,
            "params_hash": params.params_hash(),
            "observation_version": OBSERVATION_VERSION,
            "observation_hash": observation_hash(),
            "structure_counts": structure_counts(
                result, history_bars[-1].dt.date().isoformat()
            ),
            "start": start,
            "end": end,
            "history_start": history_bars[0].dt.date().isoformat(),
            "history_end": history_bars[-1].dt.date().isoformat(),
            "history_bars": len(history_bars),
            "window_bars": len(window),
            "as_of": history_bars[-1].dt.date().isoformat(),
            "state": result.state,
            "notes": list(result.notes),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        },
        "events": {"items": events, "count": len(events)},
        "alerts": alerts,
        "backtest": backtest,
        "probability": {**probability, "pooled_reference": pooled_reference},
    }
