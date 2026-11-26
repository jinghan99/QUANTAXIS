"""多周期共振（P4-04）。

规则（对应 ``doc/chan/01-spec-v0.1.md`` C-10.3）：

1. **大级别定方向**：只在大级别「上涨 / 盘整」中接受做多信号；「下跌」一律拒绝；
2. **小级别定买点**：买点来自小级别 B1/B2/B3；
3. **大级别背驰段降权**：大级别最近信号为 S1/S2（趋势衰竭）时，权重 ×0.5；
4. 大级别价格位于中枢下方（``below``）时，买入权重再 ×0.5；
5. 卖出信号不受方向限制（用于离场），权重按同样规则计算后不低于 0.5。

本模块只做“信号筛选与加权”，不下单、不落库。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from ...QAIndicator.chan.engine import ChanResult
from ...QAIndicator.chan.signals import Signal

__all__ = ["ResonanceSignal", "resonance_signals", "coarse_state", "summarize"]


@dataclass
class ResonanceSignal:
    symbol: str
    fine_level: str
    coarse_level: str
    fine_type: str
    direction: int
    dt: datetime
    price: float
    invalidate: float
    coarse_trend: str
    coarse_pos: str
    weight: float
    fine_uid: str = ""
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "fine_level": self.fine_level,
            "coarse_level": self.coarse_level,
            "fine_type": self.fine_type,
            "direction": self.direction,
            "dt": self.dt.isoformat(sep=" "),
            "price": round(self.price, 4),
            "invalidate": round(self.invalidate, 4),
            "coarse_trend": self.coarse_trend,
            "coarse_pos": self.coarse_pos,
            "weight": round(self.weight, 4),
            "fine_uid": self.fine_uid,
            "reasons": self.reasons,
        }


def _price_at(result: ChanResult, dt: datetime) -> Optional[float]:
    last = None
    for b in result.bars_raw:
        if b.dt <= dt:
            last = b.close
        else:
            break
    return last


def coarse_state(result: ChanResult, dt: datetime) -> Tuple[str, str]:
    """返回 ``(走势类型, 中枢位置)``，取 ``dt`` 及之前最近的一段。"""
    trends = [t for t in result.trends if t.sdt <= dt]
    kind = trends[-1].kind if trends else "未知"

    zs = [z for z in result.zs_list if z.sdt <= dt]
    pos = "未知"
    if zs:
        price = _price_at(result, dt)
        if price is not None:
            z = zs[-1]
            if price > z.zg:
                pos = "above"
            elif price < z.zd:
                pos = "below"
            else:
                pos = "inside"
    return kind, pos


def _last_signal_before(result: ChanResult, dt: datetime) -> Optional[Signal]:
    best = None
    for s in result.signals:
        when = s.dt_confirm or s.dt
        if when <= dt and (best is None or when > (best.dt_confirm or best.dt)):
            best = s
    return best


def resonance_signals(
    fine: ChanResult,
    coarse: ChanResult,
    horizon_days: int = 120,
) -> List[ResonanceSignal]:
    """对 ``fine`` 的每个信号做大小级别共振筛选。"""
    out: List[ResonanceSignal] = []
    symbol = fine.symbol or coarse.symbol
    coarse_level = coarse.freq
    fine_level = fine.freq

    for sig in fine.signals:
        when = sig.dt_confirm or sig.dt
        kind, pos = coarse_state(coarse, when)
        last = _last_signal_before(coarse, when)
        reasons: List[str] = []
        weight = 1.0

        if sig.direction > 0:
            if kind == "下跌":
                reasons.append("coarse_down_reject")
                continue
            if kind == "未知":
                reasons.append("coarse_unknown")
                weight *= 0.5
            elif kind == "盘整":
                reasons.append("coarse_consolidation")
                weight *= 0.8
            else:
                reasons.append("coarse_up")

            if last is not None and last.type in ("S1", "S2"):
                reasons.append("coarse_bc_discount")
                weight *= 0.5
            if pos == "below":
                reasons.append("coarse_below_zs")
                weight *= 0.5
        else:
            reasons.append("exit_signal")
            if last is not None and last.type in ("B1", "B2") and (
                when - (last.dt_confirm or last.dt)
            ) <= timedelta(days=horizon_days):
                reasons.append("coarse_bc_discount")
                weight *= 0.5

        out.append(
            ResonanceSignal(
                symbol=symbol,
                fine_level=fine_level,
                coarse_level=coarse_level,
                fine_type=sig.type,
                direction=sig.direction,
                dt=when,
                price=sig.price_trigger,
                invalidate=sig.price_invalidate,
                coarse_trend=kind,
                coarse_pos=pos,
                weight=round(max(weight, 0.25), 4),
                fine_uid=getattr(sig, "uid", ""),
                reasons=reasons,
            )
        )
    return out


def summarize(signals: Sequence[ResonanceSignal]) -> Dict[str, int]:
    """计数汇总，便于统计脚本与端点直接使用。"""
    stats = {
        "total": len(signals),
        "buy": sum(1 for s in signals if s.direction > 0),
        "sell": sum(1 for s in signals if s.direction < 0),
        "discounted": sum(1 for s in signals if s.weight < 1.0),
    }
    for s in signals:
        for r in s.reasons:
            stats[r] = stats.get(r, 0) + 1
    return stats
