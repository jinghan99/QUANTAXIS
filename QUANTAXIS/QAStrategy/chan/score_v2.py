"""缠论买点评分 V2.0（纯计算，0~100）。

依据：``doc/chan/08-score-v2.md`` 的《缠论量化交易评分系统 V2.0》。

四个模型
--------
- ``B1``：左侧，下跌趋势背驰；
- ``B2``：右侧，一买后的回调结束；
- ``B3``：右侧，中枢突破后的回踩不重入；
- ``T4``：趋势延续（辅助模型，不属于标准三类买点）。

口径声明（必须随结果一起读）
--------------------------
- 只使用**当前时点可得**的日线结构、MACD、成交量、均线与（由日线重采样的）周线；
- “次级别/60 分钟”小项**按实际数据判定**：传入 ``minute_bars`` 且长度足够时正常计分，
  否则记 ``missing``、不加分，并降低数据完整度（不预设“永远没有”）；
- 缺失数据不按满足条件处理；
- 总分只由**可计算项**累加，``completeness < 0.70`` 时不输出正式评级；
- 右侧模型（B2/B3/T4）风险收益比 < 1.5 直接硬性排除；B1 不设该门槛。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Sequence

__all__ = [
    "attach_minute",
    "GRADE_BANDS",
    "MIN_COMPLETENESS",
    "MIN_RR_RIGHT_SIDE",
    "Side",
    "build_metrics",
    "score_candidate_v2",
    "grade_of",
    "detect_trend_continuation",
]

GRADE_BANDS = ((90.0, "S+"), (85.0, "S"), (75.0, "A"), (65.0, "B"), (50.0, "C"))
MIN_COMPLETENESS = 0.70
#: 结构“未破坏”的容差：收盘价不低于中枢下沿的该比例（实现近似，非 V2 文档硬性值）
STRUCTURE_BREAK_TOLERANCE = 0.10
MIN_RR_RIGHT_SIDE = 1.5
RIGHT_SIDE_MODELS = ("B2", "B3", "T4")


class Side:
    LEFT = "left"
    RIGHT = "right"


def grade_of(score: float) -> str:
    for threshold, grade in GRADE_BANDS:
        if score >= threshold:
            return grade
    return "D"


# ---------------------------------------------------------------------------
# 指标装配
# ---------------------------------------------------------------------------
def _mean(values: Sequence[float]) -> Optional[float]:
    usable = [v for v in values if v is not None]
    return sum(usable) / len(usable) if usable else None


def _ma(closes: Sequence[float], period: int) -> Optional[float]:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def _slope(values: Sequence[float], lookback: int = 5) -> Optional[float]:
    if len(values) < lookback + 1:
        return None
    base = values[-lookback - 1]
    if base == 0:
        return None
    return values[-1] / base - 1


def _weekly_closes(bars: Sequence) -> List[float]:
    weekly: List[float] = []
    current = None
    for bar in bars:
        key = (bar.dt.isocalendar().year, bar.dt.isocalendar().week)
        if current is None or key != current:
            weekly.append(float(bar.close))
            current = key
        else:
            weekly[-1] = float(bar.close)
    return weekly


@dataclass
class Metrics:
    """一次分析的可复用度量（按标的计算一次）。"""

    closes: List[float]
    highs: List[float]
    lows: List[float]
    volumes: List[float]
    ma: Dict[int, Optional[float]]
    slope: Dict[int, Optional[float]]
    hist: List[float]
    dif: List[float]
    weekly: List[float]
    weekly_ma: Dict[int, Optional[float]]
    high120: Optional[float]
    low120: Optional[float]
    volume_ma: Dict[int, Optional[float]]
    last_zs: Optional[object]
    last_trend: Optional[object]
    bis: List[object]
    trends: List[object]
    index_by_dt: Dict[datetime, int]
    as_of_dt: Optional[datetime] = None
    has_60m: bool = False
    minute_closes: List[float] = field(default_factory=list)
    minute_dif: List[float] = field(default_factory=list)
    minute_hist: List[float] = field(default_factory=list)
    minute_ma20: Optional[float] = None
    minute_slope: Optional[float] = None
    flags: Dict[str, bool] = field(default_factory=dict)

    @property
    def minute_ready(self) -> bool:
        return self.has_60m and len(self.minute_closes) >= 40

    def minute_turn_up(self) -> bool:
        if not self.minute_ready or not self.minute_ma20 or not self.minute_dif:
            return False
        return (
            self.minute_closes[-1] > self.minute_ma20
            and self.minute_dif[-1] > 0
            and (self.minute_slope or 0.0) > 0
        )

    def minute_divergence(self) -> bool:
        """60 分钟级别的价格新低 + MACD 底部背驰（不依赖严格笔划分）。"""
        if not self.minute_ready:
            return False
        closes, dif = self.minute_closes[-60:], self.minute_dif[-60:]
        lows = [
            i for i in range(2, len(closes) - 2)
            if closes[i] <= closes[i - 1] and closes[i] <= closes[i + 1]
            and closes[i] <= closes[i - 2] and closes[i] <= closes[i + 2]
        ]
        if len(lows) < 2:
            return False
        last, prev = lows[-1], lows[-2]
        return closes[last] < closes[prev] and dif[last] > dif[prev]

    def bar_index(self, dt: datetime) -> Optional[int]:
        return self.index_by_dt.get(dt)

    def segment_area(self, start, end) -> Optional[float]:
        i = self.bar_index(start)
        j = self.bar_index(end)
        if i is None or j is None or j <= i:
            return None
        return sum(abs(v) for v in self.hist[i:j + 1])

    @property
    def close(self) -> float:
        return self.closes[-1]

    def ratio_120(self) -> Optional[float]:
        if not self.high120 or not self.low120 or self.high120 <= self.low120:
            return None
        return (self.close - self.low120) / (self.high120 - self.low120)

    def ret(self, days: int) -> Optional[float]:
        if len(self.closes) <= days:
            return None
        base = self.closes[-days - 1]
        return self.close / base - 1 if base else None

    def vol_ratio(self, short: int, long: int) -> Optional[float]:
        s = _mean(self.volumes[-short:])
        l = _mean(self.volumes[-long:])
        if not s or not l:
            return None
        return s / l


def _macd(closes: Sequence[float], fast: int = 12, slow: int = 26,
          signal: int = 9) -> tuple[List[float], List[float], List[float]]:
    def ema(values: Sequence[float], period: int) -> List[float]:
        alpha = 2 / (period + 1)
        out: List[float] = []
        prev = None
        for value in values:
            prev = value if prev is None else alpha * value + (1 - alpha) * prev
            out.append(prev)
        return out

    if len(closes) < slow:
        return [], [], []
    fast_ema, slow_ema = ema(closes, fast), ema(closes, slow)
    dif = [a - b for a, b in zip(fast_ema, slow_ema)]
    dea = ema(dif, signal)
    hist = [(a - b) * 2 for a, b in zip(dif, dea)]
    return dif, dea, hist


def build_metrics(
    result,
    bars: Sequence,
    minute_bars: Optional[Sequence] = None,
    as_of_idx: Optional[int] = None,
) -> Metrics:
    """从 ``ChanResult`` 与日线序列装配度量（只读）。

    ``as_of_idx`` 指定**按哪一根 bar 的时点**装配：只使用该日及以前的结构、
    MACD 与 60 分钟数据，避免用未来指标给历史信号打分。
    """
    if as_of_idx is not None:
        if as_of_idx < 0 or as_of_idx >= len(bars):
            raise ValueError(f"as_of_idx={as_of_idx} 越界")
        bars = list(bars[: as_of_idx + 1])
        as_of_dt = bars[-1].dt
    else:
        bars = list(bars)
        as_of_dt = bars[-1].dt if bars else None
    closes = [float(b.close) for b in bars]
    # 真实 RawBar 一定有 high/low/vol；这里对裁剪/测试对象做兜底，避免崩溃
    highs = [float(getattr(b, "high", b.close) or b.close) for b in bars]
    lows = [float(getattr(b, "low", b.close) or b.close) for b in bars]
    volumes = [float(getattr(b, "vol", 0.0) or 0.0) for b in bars]
    hist = list(getattr(result, "hist", []) or [])
    dif = list(getattr(result, "dif", []) or [])
    # MACD 序列与 bar 对齐：长度不足时在**头部**补 0（后段索引必须对应最新 bar）
    if len(hist) < len(closes):
        hist = [0.0] * (len(closes) - len(hist)) + hist
    if len(dif) < len(closes):
        dif = [0.0] * (len(closes) - len(dif)) + dif
    hist = hist[: len(closes)]
    dif = dif[: len(closes)]
    ma = {p: _ma(closes, p) for p in (5, 10, 20, 60, 120)}
    slope = {p: (_slope(closes[-p * 2:]) if ma[p] is not None else None)
             for p in (20, 60)}
    weekly = _weekly_closes(bars)
    weekly_ma = {5: _ma(weekly, 5), 20: _ma(weekly, 20)}
    high120 = max(highs[-120:]) if len(highs) >= 20 else max(highs)
    low120 = min(lows[-120:]) if len(lows) >= 20 else min(lows)
    volume_ma = {p: _mean(volumes[-p:]) for p in (5, 10, 20)}
    trends = [
        t for t in (getattr(result, "trends", []) or [])
        if as_of_dt is None or getattr(t, "edt", as_of_dt) <= as_of_dt
    ]
    zs_list = [
        z for z in (getattr(result, "zs_list", []) or [])
        if as_of_dt is None or getattr(z, "edt", as_of_dt) <= as_of_dt
    ]
    bis_all = [
        b for b in (getattr(result, "bis", []) or [])
        if as_of_dt is None or getattr(b, "edt", as_of_dt) <= as_of_dt
    ]
    minute_closes: List[float] = []
    minute_dif: List[float] = []
    minute_hist: List[float] = []
    if minute_bars:
        if as_of_dt is not None:
            minute_bars = [b for b in minute_bars if getattr(b, "dt", as_of_dt) <= as_of_dt]
        minute_closes = [float(getattr(b, "close", 0.0)) for b in minute_bars]
        minute_dif, _, minute_hist = _macd(minute_closes)
    minute_ma20 = _ma(minute_closes, 20) if minute_closes else None
    minute_slope = _slope(minute_closes, 5) if minute_closes else None
    return Metrics(
        closes=closes, highs=highs, lows=lows, volumes=volumes,
        ma=ma, slope=slope, hist=hist, dif=dif,
        weekly=weekly, weekly_ma=weekly_ma,
        high120=high120, low120=low120, volume_ma=volume_ma,
        last_zs=zs_list[-1] if zs_list else None,
        last_trend=trends[-1] if trends else None,
        trends=trends,
        bis=bis_all,
        as_of_dt=as_of_dt,
        index_by_dt={b.dt: i for i, b in enumerate(bars)},
        has_60m=bool(minute_bars) and len(minute_closes) >= 40,
        minute_closes=minute_closes,
        minute_dif=minute_dif,
        minute_hist=minute_hist,
        minute_ma20=minute_ma20,
        minute_slope=minute_slope,
        flags={
            "macd": bool(hist),
            "weekly": len(weekly) >= 5,
            "minute": bool(minute_bars) and len(minute_closes) >= 40,
        },
    )


def attach_minute(metrics: "Metrics", minute_bars: Optional[Sequence]) -> None:
    """把 60 分钟数据挂到已构建的 metrics 上（用于候选二次装配）。"""
    if not minute_bars:
        return
    closes = [float(getattr(b, "close", 0.0)) for b in minute_bars]
    dif, _, hist = _macd(closes)
    metrics.minute_closes = closes
    metrics.minute_dif = dif
    metrics.minute_hist = hist
    metrics.minute_ma20 = _ma(closes, 20)
    metrics.minute_slope = _slope(closes, 5)
    metrics.has_60m = len(closes) >= 40
    metrics.flags["minute"] = metrics.has_60m


# ---------------------------------------------------------------------------
# 评分辅助
# ---------------------------------------------------------------------------
def _pack(parts: Dict[str, dict], **extra) -> dict:
    earned = sum(p.get("score", 0.0) for p in parts.values())
    available = sum(
        p["max"] for p in parts.values()
        if p.get("status") in ("available", "unavailable")
    )
    total_max = sum(p["max"] for p in parts.values())
    completeness = available / total_max if total_max else 0.0
    score = round(earned, 2)
    return {
        "score": score,
        "grade": grade_of(score) if completeness >= MIN_COMPLETENESS else None,
        "grade_conservative": completeness < 0.999,
        "completeness": round(completeness, 4),
        "parts": parts,
        **extra,
    }


def _rr(metrics: Metrics, signal, target: Optional[float]) -> Optional[float]:
    close = metrics.close
    stop = float(getattr(signal, "price_invalidate", 0.0) or 0.0)
    if stop <= 0 or stop >= close or not target or target <= close:
        return None
    return round((target - close) / (close - stop), 4)


def _rr_score(rr: Optional[float], full: int) -> tuple[float, str]:
    if rr is None:
        # 不是“缺数据”，而是没有有效目标位/止损不成立 → 0 分但不降低完整度
        return 0.0, "unavailable"
    table = ((3.0, 1.0), (2.5, 0.9), (2.0, 0.7), (1.5, 0.5), (1.0, 0.2))
    for threshold, ratio in table:
        if rr >= threshold:
            return round(full * ratio, 2), "available"
    return 0.0, "available"


def _down_trend(metrics: Metrics):
    """B1 关注的下跌趋势：优先包含最后中枢的那一段，否则取最近一段。"""
    trends = list(getattr(metrics, "trends", []) or [])
    last_zs = metrics.last_zs
    if last_zs is not None:
        for trend in trends:
            if last_zs in (getattr(trend, "zs_list", []) or []):
                return trend
    for trend in reversed(trends):
        if getattr(trend, "kind", "") == "下跌":
            return trend
    return trends[-1] if trends else None


def _b1_trend(metrics: Metrics) -> tuple[float, float]:
    trend = _down_trend(metrics) if metrics.last_trend is not None else None
    kind = getattr(trend, "kind", "") if trend is not None else ""
    zs_count = getattr(trend, "zs_count", 0) if trend is not None else 0
    if kind != "下跌":
        # 条件不满足：0 分，但该项仍属于“可计算”，不能缩小分母
        return 0.0, 20.0
    clarity = 5.0
    completeness = 5.0 if zs_count >= 2 and len(metrics.bis) >= 6 else 0.0
    high = max(metrics.highs[-120:]) if metrics.highs else metrics.close
    decline = metrics.close / high - 1 if high else 0.0
    sufficient = 4.0 if decline <= -0.10 and zs_count >= 2 else 0.0
    low = min(metrics.lows[-120:]) if metrics.lows else metrics.close
    near_end = 3.0 if low > 0 and (metrics.close - low) / low <= 0.05 else 0.0
    areas = [
        metrics.segment_area(bi.sdt, bi.edt)
        for bi in metrics.bis[-4:]
        if getattr(bi, "direction", 0) < 0
    ]
    areas = [a for a in areas if a is not None]
    decay = 3.0 if len(areas) >= 2 and areas[-1] < areas[-2] else 0.0
    return clarity + completeness + sufficient + near_end + decay, 20.0


def _b1_macd(metrics: Metrics) -> tuple[float, float, str]:
    down = [bi for bi in metrics.bis if getattr(bi, "direction", 0) < 0]
    if len(down) < 2:
        return 0.0, 25.0, "missing"
    last, prev = down[-1], down[-2]
    area_last = metrics.segment_area(last.sdt, last.edt)
    area_prev = metrics.segment_area(prev.sdt, prev.edt)
    i_last = metrics.bar_index(last.edt)
    i_prev = metrics.bar_index(prev.edt)
    if area_last is None or area_prev is None or i_last is None or i_prev is None:
        return 0.0, 25.0, "missing"
    low_last = float(getattr(last, "low", 0.0))
    low_prev = float(getattr(prev, "low", 0.0))
    score = 0.0
    if low_last < low_prev and area_last < area_prev:
        score += 8.0
    if area_last <= 0.8 * area_prev:
        score += 6.0
    if metrics.dif[i_last] > metrics.dif[i_prev]:
        score += 4.0
    recent = [
        a for a in (
            metrics.segment_area(bi.sdt, bi.edt)
            for bi in down[-3:]
        ) if a is not None
    ]
    if len(recent) >= 2 and all(b <= a for a, b in zip(recent, recent[1:])):
        score += 4.0
    # 次级别（60 分钟）背驰：有数据才计分
    if metrics.minute_ready:
        if metrics.minute_divergence():
            score += 3.0
        return score, 25.0, "available"
    return score, 25.0, "partial"


def _b1_structure(result, signal, metrics: Metrics) -> tuple[float, float, str]:
    evidence = getattr(signal, "evidence", {}) or {}
    has_zs = bool(evidence.get("zs_uid"))
    score = 8.0 if has_zs else 0.0
    confirmed = 4.0 if getattr(signal, "dt_confirm", None) is not None else 0.0
    level_clear = 2.0 if getattr(metrics.last_zs, "level", None) == 1 else 0.0
    last_zs = metrics.last_zs
    intact = 2.0 if (
        last_zs is not None
        and metrics.close >= float(last_zs.zd) * (1 - STRUCTURE_BREAK_TOLERANCE)
    ) else 0.0
    if metrics.minute_ready:
        if metrics.minute_turn_up():
            score += 4.0
        return score + confirmed + level_clear + intact, 20.0, "available"
    return score + confirmed + level_clear + intact, 20.0, "partial"


def _multi_timeframe(metrics: Metrics, model: str) -> tuple[float, float, str]:
    close = metrics.close
    ma20, ma60 = metrics.ma[20], metrics.ma[60]
    weekly = metrics.weekly
    weekly_ma20 = metrics.weekly_ma.get(20)
    if model == "B1":
        ratio = metrics.ratio_120()
        score = 4.0 if ratio is not None and ratio <= 0.30 else 0.0
        score += 5.0 if weekly_ma20 and weekly and weekly[-1] >= weekly_ma20 else 0.0
        low120 = metrics.low120 or close
        score += 3.0 if low120 and (close - low120) / low120 <= 0.10 else 0.0
        last_zs = metrics.last_zs
        score += 3.0 if last_zs is not None and abs(close - float(last_zs.zd)) / float(last_zs.zd) <= 0.05 else 0.0
        return score, 15.0, "available"
    # 右侧模型：日线 + 周线可算，60 分钟 missing
    score = 4.0 if ma20 and close > ma20 else 0.0
    if model == "B2":
        score += 3.0 if weekly_ma20 and weekly and weekly[-1] >= weekly_ma20 * 0.95 else 0.0
        if metrics.minute_ready:
            score += 3.0 if metrics.minute_closes[-1] > (metrics.minute_ma20 or 0) else 0.0
            return score, 10.0, "available"
        return score, 10.0, "partial"
    score += 4.0 if weekly_ma20 and weekly and weekly[-1] >= weekly_ma20 else 0.0
    if metrics.minute_ready:
        score += 2.0 if metrics.minute_turn_up() else 0.0
        return score, 10.0, "available"
    return score, 10.0, "partial"


def _volume_block(metrics: Metrics, model: str) -> tuple[float, float, str]:
    short5, short10, long20 = (metrics.volume_ma.get(p) for p in (5, 10, 20))
    if not short5 or not long20:
        return 0.0, 10.0, "missing"
    last = metrics.volumes[-1] if metrics.volumes else 0.0
    if model == "B1":
        score = 3.0 if short5 <= long20 * 0.8 else 0.0
        score += 3.0 if last >= long20 * 1.2 else 0.0
        score += 2.0 if short10 and short5 > short10 else 0.0
        score += 2.0 if last < short5 else 0.0
        return score, 10.0, "available"
    if model == "B2":
        score = 3.0 if short10 and short5 > short10 else 0.0
        score += 3.0 if short5 <= long20 * 0.9 else 0.0
        score += 4.0 if last >= short5 * 1.1 else 0.0
        return score, 10.0, "available"
    # B3/T4：总共 5 分
    score = 2.0 if last >= long20 * 1.2 else 0.0
    score += 2.0 if short5 <= long20 else 0.0
    score += 1.0 if short10 and short5 > short10 else 0.0
    return score, 5.0, "available"


# ---------------------------------------------------------------------------
# 三个标准买点
# ---------------------------------------------------------------------------
def score_b1(result, signal, metrics: Metrics) -> dict:
    trend_score, trend_max = _b1_trend(metrics)
    macd_score, macd_max, macd_status = _b1_macd(metrics)
    struct_score, struct_max, struct_status = _b1_structure(result, signal, metrics)
    mtf_score, mtf_max, mtf_status = _multi_timeframe(metrics, "B1")
    vol_score, vol_max, vol_status = _volume_block(metrics, "B1")
    last_zs = metrics.last_zs
    target = float(getattr(last_zs, "zg", 0.0) or 0.0) if last_zs is not None else None
    rr = _rr(metrics, signal, target)
    rr_score, rr_status = _rr_score(rr, 10)
    parts = {
        "trend": {"score": round(trend_score, 2), "max": trend_max, "status": "available"},
        "macd": {"score": round(macd_score, 2), "max": macd_max, "status": macd_status},
        "structure": {"score": round(struct_score, 2), "max": struct_max, "status": struct_status},
        "multi_timeframe": {"score": round(mtf_score, 2), "max": mtf_max, "status": mtf_status},
        "volume": {"score": round(vol_score, 2), "max": vol_max, "status": vol_status},
        "risk_reward": {"score": rr_score, "max": 10, "status": rr_status},
    }
    return _pack(parts, model="B1", side=Side.LEFT, risk_reward=rr,
                 hard_filter={"passed": True, "reasons": []})


def _b2_parent(result, signal, metrics: Metrics):
    evidence = getattr(signal, "evidence", {}) or {}
    uid = evidence.get("b1_uid")
    if not uid:
        return None
    for item in getattr(result, "signals", []) or []:
        if getattr(item, "uid", "") != uid:
            continue
        if metrics.as_of_dt is not None and getattr(item, "dt_confirm", None):
            if item.dt_confirm > metrics.as_of_dt:
                continue
        return item
    return None


def score_b2(result, signal, metrics: Metrics) -> dict:
    parent = _b2_parent(result, signal, metrics)
    close = metrics.close
    low120 = metrics.low120 or close
    parent_ok = parent is not None
    parent_price = float(getattr(parent, "price_trigger", 0.0) or 0.0) if parent_ok else 0.0

    # 1) 前期一买有效性 10
    valid = (5.0 if parent_ok else 0.0)
    valid += (3.0 if parent_ok and close > float(getattr(parent, "price_invalidate", 0.0) or 0.0) else 0.0)
    high_since = max(metrics.highs[-60:]) if metrics.highs else close
    valid += (2.0 if parent_price and high_since >= parent_price * 1.05 else 0.0)

    # 2) 首次上涨力度 15
    up = [bi for bi in metrics.bis if getattr(bi, "direction", 0) > 0][-2:]
    impulse = 5.0 if up and (up[-1].high / max(up[-1].low, 1e-9) - 1) >= 0.03 else 0.0
    impulse += 4.0 if len(up) >= 2 else 0.0
    impulse += 3.0 if up and up[-1].high >= max(metrics.highs[-20:]) * 0.98 else 0.0
    dif_improve = 3.0 if metrics.dif and metrics.dif[-1] > metrics.dif[-20] else 0.0

    # 3) 回调结构质量 25
    down = [bi for bi in metrics.bis if getattr(bi, "direction", 0) < 0]
    last_down = down[-1] if down else None
    pullback_ok = 7.0 if last_down is not None and len(metrics.bis) >= 4 else 0.0
    hold_low = 6.0 if parent_price and metrics.close > parent_price else 0.0
    retrace = None
    if up and last_down is not None:
        gain = up[-1].high - up[-1].low
        if gain > 0:
            retrace = (up[-1].high - float(getattr(last_down, "low", up[-1].low))) / gain
    pull_amp = 4.0 if retrace is not None and 0.236 <= retrace <= 0.618 else 0.0
    no_new_down = 4.0 if getattr(metrics.last_trend, "kind", "") != "下跌" else 0.0
    end_ok = 4.0 if close >= low120 * 1.02 else 0.0

    # 4) 二买确认 20（次级别 5 分 missing）
    confirmed = (6.0 if getattr(signal, "dt_confirm", None) is not None else 0.0)
    if metrics.minute_ready and metrics.minute_turn_up():
        confirmed += 5.0
    breakout = 5.0 if up and close >= up[-1].high * 0.99 else 0.0
    leave = 4.0 if up and close > up[-1].low else 0.0

    # 5) 多周期 10
    mtf_score, mtf_max, mtf_status = _multi_timeframe(metrics, "B2")

    # 6) 成交量 10
    vol_score, vol_max, vol_status = _volume_block(metrics, "B2")

    # 7) RR 10（目标=最近中枢上沿，否则 120 日高点）
    target = None
    if metrics.last_zs is not None:
        target = float(getattr(metrics.last_zs, "zg", 0.0) or 0.0)
    if not target or target <= close:
        target = metrics.high120
    rr = _rr(metrics, signal, target)
    rr_score, rr_status = _rr_score(rr, 10)

    parts = {
        "parent": {"score": round(valid, 2), "max": 10, "status": "available" if parent_ok else "missing"},
        "impulse": {"score": round(impulse + dif_improve, 2), "max": 15, "status": "available"},
        "pullback": {"score": round(pullback_ok + hold_low + pull_amp + no_new_down + end_ok, 2), "max": 25, "status": "available"},
        "confirm": {"score": round(confirmed + breakout + leave, 2), "max": 20,
                    "status": "available" if metrics.minute_ready else "partial"},
        "multi_timeframe": {"score": round(mtf_score, 2), "max": mtf_max, "status": mtf_status},
        "volume": {"score": round(vol_score, 2), "max": vol_max, "status": vol_status},
        "risk_reward": {"score": rr_score, "max": 10, "status": rr_status},
    }
    reasons = []
    if parent is not None and close <= float(getattr(parent, "price_invalidate", 0.0) or 0.0):
        reasons.append("前期一买已失效")
    if rr is not None and rr < MIN_RR_RIGHT_SIDE:
        reasons.append(f"风险收益比 {rr:.2f} < {MIN_RR_RIGHT_SIDE}")
    return _pack(parts, model="B2", side=Side.RIGHT, risk_reward=rr,
                 hard_filter={"passed": not reasons, "reasons": reasons})


def score_b3(result, signal, metrics: Metrics) -> dict:
    zs = metrics.last_zs
    close = metrics.close
    zg = float(getattr(zs, "zg", 0.0) or 0.0) if zs is not None else 0.0
    zd = float(getattr(zs, "zd", 0.0) or 0.0) if zs is not None else 0.0
    # 1) 中枢识别 20
    exists = 7.0 if zs is not None else 0.0
    bounds = 5.0 if zg > zd > 0 else 0.0
    level_clear = 4.0 if getattr(zs, "level", None) == 1 else 0.0
    complete = 4.0 if getattr(zs, "seg_cnt", 0) >= 3 else 0.0
    # 2) 突破力度 20
    leave = 7.0 if zg and close > zg else 0.0
    leave_struct = 5.0 if zg and close > zg and metrics.slope.get(20, 0) and metrics.slope[20] > 0 else 0.0
    close_confirm = 4.0 if zg and close >= zg * 1.005 else 0.0
    amplitude = 2.0 if zg and close >= zg * 1.01 else 0.0
    momentum = 2.0 if metrics.dif and metrics.dif[-1] > 0 else 0.0
    # 3) 回抽 20
    pull_ok = 5.0 if len(metrics.bis) >= 3 else 0.0
    no_reenter = 7.0 if zg and metrics.lows[-1] >= zg * 0.995 else 0.0
    hold_low = 3.0 if zd and metrics.lows[-1] > zd else 0.0
    pull_amp = 3.0 if zg and close >= zg * 0.98 else 0.0
    near_support = 2.0 if zg and abs(close - zg) / zg <= 0.02 else 0.0
    # 4) 确认 20（次级别 5 missing）
    outside = 7.0 if zg and metrics.lows[-1] >= zg * 0.995 else 0.0
    sub_turn = 5.0 if metrics.minute_ready and metrics.minute_turn_up() else 0.0
    breakout_high = 5.0 if metrics.highs and close >= max(metrics.highs[-5:]) * 0.99 else 0.0
    price_confirm = 3.0 if zg and close > zg else 0.0
    # 5) 多周期 10 / 6) 量 5
    mtf_score, mtf_max, mtf_status = _multi_timeframe(metrics, "B3")
    vol_score, vol_max, vol_status = _volume_block(metrics, "B3")
    # 7) RR 5
    target = metrics.high120
    rr = _rr(metrics, signal, target)
    rr_score, rr_status = _rr_score(rr, 5)

    parts = {
        "zone": {"score": round(exists + bounds + level_clear + complete, 2), "max": 20,
                 "status": "available" if zs is not None else "missing"},
        "breakout": {"score": round(leave + leave_struct + close_confirm + amplitude + momentum, 2), "max": 20,
                     "status": "available"},
        "pullback": {"score": round(pull_ok + no_reenter + hold_low + pull_amp + near_support, 2), "max": 20,
                     "status": "available"},
        "confirm": {"score": round(outside + sub_turn + breakout_high + price_confirm, 2), "max": 20,
                    "status": "available" if metrics.minute_ready else "partial"},
        "multi_timeframe": {"score": round(mtf_score, 2), "max": mtf_max, "status": mtf_status},
        "volume": {"score": round(vol_score, 2), "max": vol_max, "status": vol_status},
        "risk_reward": {"score": rr_score, "max": 5, "status": rr_status},
    }
    reasons = []
    if zs is None or zg <= zd:
        reasons.append("中枢边界无法确定")
    if zg and metrics.lows[-1] < zg * 0.995:
        reasons.append("回抽重新进入中枢")
    if rr is not None and rr < MIN_RR_RIGHT_SIDE:
        reasons.append(f"风险收益比 {rr:.2f} < {MIN_RR_RIGHT_SIDE}")
    return _pack(parts, model="B3", side=Side.RIGHT, risk_reward=rr,
                 hard_filter={"passed": not reasons, "reasons": reasons})


# ---------------------------------------------------------------------------
# 模型四：趋势延续（辅助）
# ---------------------------------------------------------------------------
def detect_trend_continuation(result, bars: Sequence) -> Optional[dict]:
    """检测趋势延续候选（日线，纯规则，不改变 B1/B2/B3 信号集）。

    条件（全部满足才算候选）：
    1. ``close > MA20 > MA60`` 且 MA20 上行；
    2. 近 20 日高点/低点高于前 20 日（高低点抬高）；
    3. 最近 3–10 根出现 ≤8% 回调，且回调量能收缩；
    4. 当日收盘突破前 5 日高点。
    """
    if len(bars) < 80:
        return None
    closes = [float(b.close) for b in bars]
    # 真实 RawBar 一定有 high/low/vol；这里对裁剪/测试对象做兜底，避免崩溃
    highs = [float(getattr(b, "high", b.close) or b.close) for b in bars]
    lows = [float(getattr(b, "low", b.close) or b.close) for b in bars]
    volumes = [float(getattr(b, "vol", 0.0) or 0.0) for b in bars]
    ma20 = sum(closes[-20:]) / 20
    ma60 = sum(closes[-60:]) / 60
    ma20_prev = sum(closes[-25:-5]) / 20
    if not (closes[-1] > ma20 > ma60 and ma20 > ma20_prev):
        return None
    if max(highs[-20:]) <= max(highs[-40:-20]) or min(lows[-20:]) <= min(lows[-40:-20]):
        return None
    recent_high = max(highs[-10:])
    pullback = closes[-1] / recent_high - 1
    if pullback < -0.08:
        return None
    # 回调段（突破前 5 根）缩量，而不是要求突破当天缩量
    if sum(volumes[-10:-5]) / 5 > sum(volumes[-20:]) / 20 * 1.1:
        return None
    if closes[-1] < max(highs[-6:-1]):
        return None
    last = bars[-1]
    return {
        "kind": "T4",
        "dt": last.dt,
        "dt_confirm": last.dt,
        "price_trigger": closes[-1],
        "price_invalidate": round(min(lows[-5:]), 4),
        "strength": 0.5,
        "evidence": {"obs": {"trend_stage": {"stage": "main_up"},
                             "zero_axis": {"below_zero": False},
                             "pullback_zero": {"touched": False}},
                     "trend_continuation": True},
    }


def score_t4(result, candidate: dict, metrics: Metrics) -> dict:
    """趋势延续模型：只对**检测条件之外**的强度给分，避免自证式满分。

    检测已保证：close>MA20>MA60、MA20 上行、20 日高低点抬高、回调缩量、
    突破前 5 日高。因此这里改为评估“强度/质量”：趋势斜率与幅度、上涨结构、
    突破幅度与量能、回调深度、周线与 60 分钟共振。
    """
    close = metrics.close
    ma20, ma60 = metrics.ma.get(20), metrics.ma.get(60)
    highs, lows, vols = metrics.highs, metrics.lows, metrics.volumes
    ret20 = metrics.ret(20) or 0.0
    ret60 = metrics.ret(60) or 0.0
    up = [bi for bi in metrics.bis if getattr(bi, "direction", 0) > 0]

    # 1) 中期趋势强度 20：要求斜率/幅度，而不是“在均线上”本身
    trend = 0.0
    trend += 5.0 if ret60 >= 0.10 else 0.0
    trend += 4.0 if (metrics.slope.get(20) or 0.0) >= 0.02 else 0.0
    trend += 4.0 if (metrics.slope.get(60) or 0.0) > 0.0 else 0.0
    trend += 4.0 if ma20 and 0.0 <= close / ma20 - 1 <= 0.05 else 0.0
    trend += 3.0 if (len(highs) >= 80 and max(highs[-40:]) > max(highs[-80:-40])) else 0.0

    # 2) 缠论上涨结构 20：笔的数量/力度/新高
    struct = 0.0
    struct += 5.0 if len(up) >= 2 else 0.0
    if up:
        last = up[-1]
        struct += 5.0 if (last.high / max(last.low, 1e-9) - 1) >= 0.10 else 0.0
        struct += 4.0 if lows and lows[-1] > float(last.low) else 0.0
        struct += 3.0 if close > float(last.high) else 0.0
        struct += 3.0 if getattr(last, "length", 0) >= 5 else 0.0
    # 3) 突破质量 15：幅度区间 + 量能
    prior_high = max(highs[-6:-1]) if len(highs) >= 6 else close
    amp = close / prior_high - 1 if prior_high else 0.0
    breakout = 0.0
    breakout += 5.0 if 0.0 < amp <= 0.06 else 0.0
    breakout += 4.0 if amp >= 0.005 else 0.0
    breakout += 3.0 if (metrics.vol_ratio(3, 20) or 0.0) >= 1.2 else 0.0
    breakout += 3.0 if amp <= 0.08 else 0.0

    # 4) 回调质量 15：深度区间、缩量、守住 MA20、回弹幅度
    recent_high = max(highs[-10:]) if highs else close
    depth = close / recent_high - 1 if recent_high else 0.0
    pull = 0.0
    pull += 4.0 if -0.08 <= depth <= -0.02 else 0.0
    pull += 4.0 if (metrics.vol_ratio(5, 20) or 1.0) <= 0.9 else 0.0
    pull += 4.0 if (ma20 is not None and lows and lows[-1] > ma20) else 0.0
    pull += 3.0 if (min(lows[-5:]) > 0 and close / min(lows[-5:]) - 1 >= 0.02) else 0.0

    # 5) 多周期共振 10：周线 5 + 60 分钟 3 + 无过热 2
    weekly = metrics.weekly
    weekly_ma20 = metrics.weekly_ma.get(20)
    mtf = 5.0 if weekly_ma20 and weekly and weekly[-1] >= weekly_ma20 else 0.0
    if metrics.minute_ready:
        mtf += 3.0 if metrics.minute_turn_up() else 0.0
    mtf += 2.0 if ret20 < 0.25 else 0.0

    # 6) 成交量配合 10：突破放量 / 回调缩量 / 再次放量
    base_vol = sum(vols[-20:]) / 20 if len(vols) >= 20 else 0.0
    breakout_vol = sum(vols[-3:]) / 3 if len(vols) >= 3 else 0.0
    pull_vol = sum(vols[-10:-3]) / 7 if len(vols) >= 10 else base_vol
    vol = 0.0
    vol += 4.0 if base_vol and breakout_vol >= base_vol * 1.2 else 0.0
    vol += 3.0 if base_vol and pull_vol <= base_vol * 0.9 else 0.0
    vol += 3.0 if (metrics.volume_ma.get(5) or 1) and vols and vols[-1] >= (metrics.volume_ma[5] or 1) * 1.05 else 0.0

    # 7) 风险收益比 10
    rr = _rr(metrics, candidate, metrics.high120)
    rr_score, rr_status = _rr_score(rr, 10)

    parts = {
        "trend": {"score": round(trend, 2), "max": 20, "status": "available"},
        "structure": {"score": round(struct, 2), "max": 20, "status": "available"},
        "breakout": {"score": round(breakout, 2), "max": 15, "status": "available"},
        "pullback": {"score": round(pull, 2), "max": 15, "status": "available"},
        "multi_timeframe": {"score": round(mtf, 2), "max": 10,
                            "status": "available" if metrics.minute_ready else "partial"},
        "volume": {"score": round(vol, 2), "max": 10, "status": "available"},
        "risk_reward": {"score": rr_score, "max": 10, "status": rr_status},
    }
    reasons = [] if (rr is None or rr >= MIN_RR_RIGHT_SIDE) else [
        f"风险收益比 {rr:.2f} < {MIN_RR_RIGHT_SIDE}"]
    return _pack(parts, model="T4", side=Side.RIGHT, risk_reward=rr,
                 hard_filter={"passed": not reasons, "reasons": reasons})


def score_candidate_v2(result, signal, metrics: Metrics) -> dict:
    """按信号类型选择模型；未知类型返回 ``None`` 分数。"""
    sig_type = str(getattr(signal, "type", "") or "")
    if sig_type == "B1":
        return score_b1(result, signal, metrics)
    if sig_type == "B2":
        return score_b2(result, signal, metrics)
    if sig_type == "B3":
        return score_b3(result, signal, metrics)
    if sig_type == "T4":
        return score_t4(result, signal, metrics)
    return {
        "score": 0.0, "grade": None, "completeness": 0.0, "parts": {},
        "model": sig_type, "side": Side.RIGHT, "risk_reward": None,
        "hard_filter": {"passed": False, "reasons": ["未定义评分模型"]},
    }
