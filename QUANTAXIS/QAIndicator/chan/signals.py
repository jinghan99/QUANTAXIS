"""三类买卖点信号。

对应 ``doc/chan/01-spec-v0.1.md``：

- C-9.1 第一买点 B1
- C-9.2 第二买点 B2
- C-9.3 第三买点 B3
- C-9.4 卖点镜像
- C-9.6 二买与三买重合
- C-9.8 失效价
- C-9.9 生命周期
- C-9.10 唯一 ID

当前实现范围
------------
- B3 / S3：完整实现（结构判定，可靠性最高）
- B1 / S1：以“趋势（≥2 中枢）+ 最后段力度弱于前一同向段”判定
- B2 / S2：B1 后的第一次次级别回调结束点
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Sequence

from .force import is_weaker, segment_force
from .observe import (
    DEFAULT_OBSERVATION,
    ObservationParams,
    last_leg_vs_first_leg,
    observation_payload,
    pullback_zero,
    reclaim_zero,
    trend_stage,
    zero_axis,
)
from .params import ChanParams
from .zs import ZS

__all__ = ["Signal", "find_signals", "make_signal_uid", "confirm_by_breakout",
           "mark_conflicts"]


@dataclass
class Signal:
    """买卖点信号。"""

    uid: str
    type: str  # B1/B2/B3/S1/S2/S3
    direction: int  # 1 买 / -1 卖
    freq: str
    dt: datetime
    price_trigger: float
    price_invalidate: float
    strength: float
    grade: str
    evidence: dict = field(default_factory=dict)
    status: str = "pending"
    dt_confirm: Optional[datetime] = None  # 结构确认时间（≥ dt），回测只认它
    lifecycle: List[dict] = field(default_factory=list)
    #: 结构极值（分型/笔端点），只用于记录，不得当作可成交价
    signal_price: Optional[float] = None
    #: 短窗口内相反方向信号（冲突仲裁）；None 表示无冲突
    conflict_with: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "uid": self.uid,
            "type": self.type,
            "direction": self.direction,
            "freq": self.freq,
            "dt": self.dt.isoformat(sep=" "),
            "price_trigger": round(self.price_trigger, 4),
            "price_invalidate": round(self.price_invalidate, 4),
            "strength": round(self.strength, 4),
            "grade": self.grade,
            "evidence": self.evidence,
            "status": self.status,
            "dt_confirm": self.dt_confirm.isoformat(sep=" ") if self.dt_confirm else None,
            "signal_price": None if self.signal_price is None else round(self.signal_price, 4),
        }


def _grade(strength: float) -> str:
    if strength >= 0.66:
        return "strong"
    if strength >= 0.33:
        return "normal"
    return "weak"


def make_signal_uid(
    symbol: str, freq: str, sig_type: str, dt: datetime, params_hash: str
) -> str:
    raw = f"{symbol}|{freq}|{sig_type}|{dt.isoformat()}|{params_hash}"
    return "SIG-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _mk(
    symbol: str,
    freq: str,
    params: ChanParams,
    sig_type: str,
    direction: int,
    dt: datetime,
    price: float,
    invalidate: float,
    strength: float,
    evidence: dict,
    status: str = "pending",
) -> Signal:
    return Signal(
        uid=make_signal_uid(symbol, freq, sig_type, dt, params.params_hash()),
        type=sig_type,
        direction=direction,
        freq=freq,
        dt=dt,
        price_trigger=price,
        price_invalidate=invalidate,
        signal_price=price,
        strength=round(max(0.0, min(1.0, strength)), 6),
        grade=_grade(strength),
        evidence=evidence,
        status=status,
        lifecycle=[
            {
                "state": status,
                "dt": dt.isoformat(sep=" "),
                "reason": "initial",
            }
        ],
    )


def _seg_force(seg, hist: Sequence[float], params: ChanParams):
    """按该段在 K 线序列中的位置切取 MACD 柱，再计算力度。"""
    start = getattr(seg, "start_pos", None)
    end = getattr(seg, "end_pos", None)
    if start is not None and end is not None:
        sub = hist[max(start, 0) : min(end, len(hist) - 1) + 1]
    else:
        fa = getattr(seg, "fx_a", None)
        fb = getattr(seg, "fx_b", None)
        if fa is not None and fb is not None:
            sub = hist[max(fa.pos - 1, 0) : min(fb.pos + 1, len(hist) - 1) + 1]
        else:
            sub = hist
    n = max(len(sub), 1)
    return segment_force(seg, sub, n, getattr(seg, "direction", 1), params)


def mark_conflicts(signals: Sequence[Signal], bars: Sequence, window: int = 5) -> List[Signal]:
    """短窗口内相反方向的买卖点互标 ``conflict_with``（不删除信号）。"""
    if window < 0 or not bars:
        return list(signals)
    index = {bar.dt: i for i, bar in enumerate(bars)}
    positioned = []
    for signal in signals:
        moment = signal.dt_confirm or signal.dt
        position = index.get(moment)
        if position is not None:
            positioned.append((position, signal))
    for i, (pos_a, a) in enumerate(positioned):
        for pos_b, b in positioned[i + 1:]:
            if a.direction == b.direction or abs(pos_a - pos_b) > window:
                continue
            a.conflict_with = a.conflict_with or b.uid
            b.conflict_with = b.conflict_with or a.uid
            a.evidence["conflict"] = True
            b.evidence["conflict"] = True
    return list(signals)


def confirm_by_breakout(signals: Sequence[Signal], bars: Sequence) -> List[Signal]:
    """用“信号 bar 极值被突破”作为可知时间（因果、无前视）。

    - 买入信号：之后某根 K 线 ``high`` 超过信号 bar 的最高价；
    - 卖出信号：之后某根 K 线 ``low`` 跌破信号 bar 的最低价；
    - 找不到则 ``dt_confirm=None``（不可交易）。
    """
    index = {b.dt: i for i, b in enumerate(bars)}
    for s in signals:
        i = index.get(s.dt)
        if i is None:
            s.dt_confirm = None
            continue
        level = bars[i].high if s.direction > 0 else bars[i].low
        s.dt_confirm = None
        for j in range(i + 1, len(bars)):
            hit = bars[j].high > level if s.direction > 0 else bars[j].low < level
            if hit:
                s.dt_confirm = bars[j].dt
                break
    return list(signals)


def find_signals(
    segments: Sequence,
    zs_list: Sequence[ZS],
    hist: Sequence[float],
    params: ChanParams | None = None,
    symbol: str = "",
    freq: str = "D",
    dif: Sequence[float] | None = None,
    dea: Sequence[float] | None = None,
    obs: "ObservationParams | None" = None,
    higher_direction: int | None = None,
    bars: Sequence | None = None,
) -> List[Signal]:
    """识别三类买卖点。``hist`` 与 ``segments`` 底层 K 线对齐。

    ``dif`` / ``dea`` 仅用于观测层（``evidence["obs"]``），不参与任何判定；
    省略时观测字段标 ``unavailable``，信号集与强度保持不变。
    """
    if params is None:
        params = ChanParams()

    out: List[Signal] = []
    bar_index = {getattr(bar, "dt", None).date(): idx
                 for idx, bar in enumerate(bars or []) if getattr(bar, "dt", None) is not None}

    def _buffer(day) -> float:
        if not bars or params.invalidate_atr_buffer <= 0:
            return 0.0
        position = bar_index.get(day)
        if position is None or position < 2:
            return 0.0
        start = max(1, position - 14)
        ranges = []
        for idx in range(start, position + 1):
            high = float(bars[idx].high)
            low = float(bars[idx].low)
            previous = float(bars[idx - 1].close)
            ranges.append(max(high - low, abs(high - previous), abs(low - previous)))
        return params.invalidate_atr_buffer * (sum(ranges) / len(ranges)) if ranges else 0.0

    # ---------- B3 / S3：中枢破坏后的第一次回抽 ----------
    for zs in zs_list:
        j = zs.end_index + 1
        if j + 1 >= len(segments):
            continue
        leave = segments[j]
        pull = segments[j + 1]
        leave_dir = getattr(leave, "direction", 0)
        pull_dir = getattr(pull, "direction", 0)

        if leave_dir > 0 and leave.high > zs.zg and pull_dir < 0 and pull.low > zs.zg:
            strength = _b3_strength(zs, leave, pull)
            out.append(
                _mk(
                    symbol,
                    freq,
                    params,
                    "B3",
                    1,
                    pull.edt,
                    pull.low,
                    zs.zg,
                    strength,
                    {
                        "zs_uid": zs.uid,
                        "zg": round(zs.zg, 4),
                        "leave_high": round(leave.high, 4),
                        "pull_low": round(pull.low, 4),
                        "b2b3_overlap": False,
                        "index": j + 1,
                    },
                )
            )
        elif (
            leave_dir < 0
            and leave.low < zs.zd
            and pull_dir > 0
            and pull.high < zs.zd
        ):
            strength = _b3_strength(zs, leave, pull)
            out.append(
                _mk(
                    symbol,
                    freq,
                    params,
                    "S3",
                    -1,
                    pull.edt,
                    pull.high,
                    zs.zd,
                    strength,
                    {
                        "zs_uid": zs.uid,
                        "zd": round(zs.zd, 4),
                        "leave_low": round(leave.low, 4),
                        "pull_high": round(pull.high, 4),
                        "index": j + 1,
                    },
                )
            )

    # ---------- B1 / S1：趋势背驰（离开段 vs 进入中枢段）----------
    seen_b1: set[tuple[str, int]] = set()
    for i in range(2, len(segments)):
        c = segments[i]
        b = segments[i - 2]
        c_dir = getattr(c, "direction", 0)
        if c_dir == 0 or c_dir != getattr(b, "direction", 0):
            continue

        # C-9.1：趋势背驰需 ≥2 中枢；仅 1 个中枢时为盘整背驰（B1_weak）
        zs_before = [z for z in zs_list if z.end_index < i]
        if not zs_before:
            continue
        weak = len(zs_before) < 2

        # B3 级别闸门（默认关闭）：要求 ≥b1_min_zs 个同级别中枢，
        # 并可选校验上级别方向（higher_direction=None 表示不校验）。
        if params.b1_level_gate:
            if len(zs_before) < params.b1_min_zs:
                continue
            if higher_direction is not None:
                if c_dir < 0 and higher_direction < 0:
                    continue
                if c_dir > 0 and higher_direction > 0:
                    continue

        last_zs = zs_before[-1]
        start_index = getattr(last_zs, "start_index", None)
        enter_index = start_index - 1 if isinstance(start_index, int) else -1
        enter = (segments[enter_index]
                 if 0 <= enter_index < len(segments)
                 and getattr(segments[enter_index], "direction", 0) == c_dir
                 else b)
        c_force = _seg_force(c, hist, params)
        b_force = _seg_force(enter, hist, params)
        if not is_weaker(c_force, b_force):
            continue
        if params.b1_dedup:
            key = (last_zs.uid, c_dir)
            if key in seen_b1:
                continue
            seen_b1.add(key)

        if weak and params.b1_weak_as_p1:
            sig_type = "P1" if c_dir < 0 else "P1S"
        else:
            sig_type = "B1" if c_dir < 0 else "S1"
        base_strength = 0.4 if weak else 0.6
        area_leave = abs(float(getattr(c_force, "area", 0.0) or 0.0))
        area_enter = abs(float(getattr(b_force, "area", 0.0) or 0.0))
        decay = 0.0
        if area_enter > 0:
            decay = max(0.0, min(1.0, (area_enter - area_leave) / area_enter))
        sig_strength = min(0.95, base_strength + 0.2 * decay)
        if params.b1_mode == "strict" and not _strict_trend_ok(
            zs_list, last_zs, c_dir, i, segments
        ):
            sig_type = "P1" if c_dir < 0 else "P1S"
            sig_strength = 0.3
        if c_dir < 0 and c.low < b.low and c.low < last_zs.zd:
            out.append(
                _mk(
                    symbol, freq, params, sig_type, 1, c.edt, c.low,
                    c.low - _buffer(c.edt.date()), sig_strength,
                    {
                        "zs_uid": last_zs.uid,
                        "c_area": c_force.area,
                        "b_area": b_force.area,
                        "estimated": c_force.estimated,
                        "index": i,
                        "weak": weak,
                        "zs_count": len(zs_before),
                        "higher_direction": higher_direction,
                        "c_sdt": c.sdt.isoformat(sep=" "),
                        "c_edt": c.edt.isoformat(sep=" "),
                    },
                    status="confirmed",
                )
            )
        elif c_dir > 0 and c.high > b.high and c.high > last_zs.zg:
            out.append(
                _mk(
                    symbol, freq, params, sig_type, -1, c.edt, c.high,
                    c.high + _buffer(c.edt.date()), sig_strength,
                    {
                        "zs_uid": last_zs.uid,
                        "c_area": c_force.area,
                        "b_area": b_force.area,
                        "estimated": c_force.estimated,
                        "index": i,
                        "c_sdt": c.sdt.isoformat(sep=" "),
                        "c_edt": c.edt.isoformat(sep=" "),
                    },
                    status="confirmed",
                )
            )

    # ---------- B2 / S2：B1/S1 后的第一次次级别回调 ----------
    for s1 in [s for s in out if s.type in ("B1", "S1")]:
        idx = s1.evidence.get("index")
        if idx is None or idx + 2 >= len(segments):
            continue
        up = segments[idx + 1]
        pull = segments[idx + 2]
        if s1.type == "B1" and getattr(up, "direction", 0) > 0 and getattr(pull, "direction", 0) < 0:
            if params.b2_parent_check:
                epsilon = max(1e-6, abs(s1.price_trigger) * 1e-4)
                if pull.low <= s1.price_trigger + epsilon:
                    continue
                if getattr(pull, "sdt", None) is not None and getattr(up, "edt", None) is not None \
                        and pull.sdt < up.edt:
                    continue
            parent_low = abs(float(s1.price_trigger)) or 1.0
            gap_ratio = max(0.0, min(0.05, (pull.low - s1.price_trigger) / parent_low))
            out.append(
                _mk(
                    symbol, freq, params, "B2", 1, pull.edt, pull.low,
                    pull.low - _buffer(pull.edt.date()),
                    min(0.9, 0.5 + gap_ratio * 4),
                    {"b1_uid": s1.uid, "parent_low": round(s1.price_trigger, 4),
                     "pull_low": round(pull.low, 4), "index": idx + 2},
                )
            )
        elif s1.type == "S1" and getattr(up, "direction", 0) < 0 and getattr(pull, "direction", 0) > 0:
            if params.b2_parent_check:
                epsilon = max(1e-6, abs(s1.price_trigger) * 1e-4)
                if pull.high >= s1.price_trigger - epsilon:
                    continue
                if getattr(pull, "sdt", None) is not None and getattr(up, "edt", None) is not None \
                        and pull.sdt < up.edt:
                    continue
            parent_high = abs(float(s1.price_trigger)) or 1.0
            gap_ratio = max(0.0, min(0.05, (s1.price_trigger - pull.high) / parent_high))
            out.append(
                _mk(
                    symbol, freq, params, "S2", -1, pull.edt, pull.high,
                    pull.high + _buffer(pull.edt.date()),
                    min(0.9, 0.5 + gap_ratio * 4),
                    {"s1_uid": s1.uid, "parent_high": round(s1.price_trigger, 4),
                     "pull_high": round(pull.high, 4), "index": idx + 2},
                )
            )

    # 观测层（C-8.15）：只写 evidence["obs"]，不改变信号集、strength、grade
    out = _attach_observations(out, segments, zs_list, dif, dea, hist, params, obs)

    # 前视修正：信号的“可知时间”是下一段走势确认之时，而非极值当天
    for sig in out:
        idx = sig.evidence.get("index")
        if idx is not None and idx + 1 < len(segments):
            sig.dt_confirm = segments[idx + 1].edt
        sig.lifecycle = [
            {
                "state": sig.status,
                "dt": sig.dt.isoformat(sep=" "),
                "confirm": sig.dt_confirm.isoformat(sep=" ") if sig.dt_confirm else None,
                "reason": "structural_signal",
            }
        ]

    if bars and params.warmup_bars > 0 and len(bars) >= params.warmup_bars:
        cutoff = bars[params.warmup_bars - 1].dt
        out = [sig for sig in out if sig.dt >= cutoff]

    # C-9.10：同一结构不得重复输出（uid 由 symbol/freq/type/dt/params 决定）
    seen = set()
    unique: List[Signal] = []
    for sig in sorted(out, key=lambda x: (x.dt, x.type)):
        if sig.uid in seen:
            continue
        seen.add(sig.uid)
        unique.append(sig)
    return unique


def _seg_range(seg, n_bars: int):
    """返回段在 MACD 序列上的 ``[start, end]``（闭区间），与 ``_seg_force`` 同源。"""
    start = getattr(seg, "start_pos", None)
    end = getattr(seg, "end_pos", None)
    if start is None or end is None:
        fa = getattr(seg, "fx_a", None)
        fb = getattr(seg, "fx_b", None)
        if fa is None or fb is None:
            return None
        start, end = fa.pos - 1, fb.pos + 1
    try:
        start = max(int(start), 0)
        end = min(int(end), n_bars - 1)
    except (TypeError, ValueError):
        return None
    if end < start:
        return None
    return start, end


def _attach_observations(
    signals: Sequence[Signal],
    segments: Sequence,
    zs_list: Sequence[ZS],
    dif: Sequence[float] | None,
    dea: Sequence[float] | None,
    hist: Sequence[float],
    params: ChanParams,
    obs: "ObservationParams | None" = None,
) -> List[Signal]:
    """把 0 轴观测写入 ``evidence["obs"]``（C-8.15）。

    只读、幂等；不修改 ``type/strength/grade/status/dt_confirm``。
    """
    out = list(signals)
    if not out:
        return out

    obs_params = obs or DEFAULT_OBSERVATION
    n = min(len(dif or ()), len(dea or ()), len(hist))
    if dif is None or dea is None or n == 0:
        for sig in out:
            sig.evidence["obs"] = observation_payload(
                zero={"status": "unavailable", "reason": "no_macd_lines"}
            )
        return out

    force_cache: dict = {}

    def force_at(index: int):
        if index in force_cache:
            return force_cache[index]
        rng = _seg_range(segments[index], n) if 0 <= index < len(segments) else None
        if rng is None:
            force_cache[index] = None
            return None
        sub = hist[rng[0] : rng[1] + 1]
        force = segment_force(
            segments[index],
            sub,
            max(len(sub), 1),
            getattr(segments[index], "direction", 1),
            params,
        )
        force_cache[index] = force
        return force

    def stage_pairs(up_to: int) -> List[dict]:
        pairs: List[dict] = []
        for j in range(0, min(up_to, len(segments) - 1) + 1):
            rng = _seg_range(segments[j], n)
            force = force_at(j)
            if rng is None or force is None:
                continue
            pairs.append(
                {
                    "direction": getattr(segments[j], "direction", 0),
                    "area": force.area,
                    "avg_force": force.avg_force,
                    "start_pos": rng[0],
                    "end_pos": rng[1],
                }
            )
        return pairs

    for sig in out:
        idx = sig.evidence.get("index")
        parts: dict = {
            "zero": {"status": "unavailable", "reason": "index_missing"},
        }
        if isinstance(idx, int) and 0 <= idx < len(segments):
            rng = _seg_range(segments[idx], n)
            if rng is None:
                parts["zero"] = {"status": "unavailable", "reason": "segment_range_missing"}
            else:
                s, e = rng
                parts["zero"] = zero_axis(dif[s : e + 1], dea[s : e + 1], obs_params)
                parts["stage"] = trend_stage(
                    dif, dea, hist, stage_pairs(idx), e, obs_params
                )
                if sig.type in ("B1", "S1"):
                    parts.update(
                        _b1_pullback_parts(
                            idx, rng, segments, zs_list, dif, n,
                            force_at, obs_params,
                        )
                    )
                elif sig.type in ("B2", "S2"):
                    parts.update(_b2_reclaim_parts(idx, segments, dif, n, obs_params))
        sig.evidence["obs"] = observation_payload(**parts, params=obs_params)
    return out


def _zs_bar_range(segments, n_bars: int, zs):
    """把中枢的 ``sdt/edt`` 映射到 MACD 序列的 bar 区间（含端点）。"""
    sdt = getattr(zs, "sdt", None)
    edt = getattr(zs, "edt", None)
    if sdt is None or edt is None:
        return None
    starts, ends = [], []
    for seg in segments:
        if getattr(seg, "edt", None) is None or getattr(seg, "sdt", None) is None:
            continue
        if seg.edt < sdt or seg.sdt > edt:
            continue
        rng = _seg_range(seg, n_bars)
        if rng is None:
            continue
        starts.append(rng[0])
        ends.append(rng[1])
    if not starts:
        return None
    return min(starts), max(ends)


def _b1_pullback_parts(idx, rng, segments, zs_list, dif, n, force_at, obs_params) -> dict:
    """B1/S1 的回拉与 c/a 对照。

    回拉窗口取**最后一个中枢**覆盖的 bar 区间（原文的“B 段中枢”），
    而不是 ``b`` 与 ``c`` 之间的单段连接，避免把中枢误缩成一段。
    """
    parts: dict = {}
    b_rng = _seg_range(segments[idx - 2], n) if idx - 2 >= 0 else None
    zs_before = [z for z in zs_list if getattr(z, "end_index", -1) < idx]
    zs_rng = _zs_bar_range(segments, n, zs_before[-1]) if zs_before else None
    # 只有当中枢真的落在 b→c 之间时才用中枢区间；否则（既有实现里 B1 的
    # 最后中枢可能远早于 b）退回“b 终点 → c 起点”的连接区间，避免 1 根 bar 的伪窗口。
    zs_useful = (
        zs_rng is not None
        and b_rng is not None
        and zs_rng[1] >= b_rng[1]
        and zs_rng[0] <= rng[0]
    )
    window_rng = zs_rng if zs_useful else (
        (b_rng[1], rng[0]) if b_rng is not None else None
    )
    if b_rng is None or window_rng is None:
        parts["pullback"] = {"status": "unavailable", "reason": "b_segment_missing"}
    else:
        ref = dif[b_rng[0] : b_rng[1] + 1]
        start = max(window_rng[0], b_rng[1])
        end = min(window_rng[1], rng[0])
        pull = dif[start : end + 1] if end >= start else []
        # 分母退化的判据用「本趋势内」的峰值（b..c），不用全历史峰值：
        # 否则早年弱趋势段的 ref 会被后来的大行情压成“弱分母”。
        local = dif[b_rng[0] : rng[1] + 1]
        local_peak = max((abs(float(v)) for v in local), default=0.0)
        parts["pullback"] = pullback_zero(pull, ref, local_peak, obs_params)
        parts["pullback"]["window"] = "zs" if zs_useful else "connect"
        parts["pullback"]["window_bars"] = len(pull)
    c_force = force_at(idx)
    a_force = force_at(idx - 4) if idx - 4 >= 0 else None
    if c_force is None or a_force is None:
        parts["cross_leg"] = {
            "status": "unavailable",
            "reason": "a_segment_missing",
            "ratio_avg_force": None,
            "ratio_area": None,
        }
    else:
        parts["cross_leg"] = last_leg_vs_first_leg(c_force, a_force, obs_params)
    return parts


def _b2_reclaim_parts(idx, segments, dif, n, obs_params) -> dict:
    """B2/S2：以 ``dt_confirm`` 所在 bar 为右端点判断“上 0 轴后回抽”。"""
    up_idx = idx - 1
    if not (0 <= up_idx < len(segments)):
        return {"reclaim": {"status": "unavailable", "reason": "up_segment_missing"}}
    up_rng = _seg_range(segments[up_idx], n)
    if up_rng is None:
        return {"reclaim": {"status": "unavailable", "reason": "up_segment_range_missing"}}
    return {"reclaim": reclaim_zero(dif, up_rng[1], obs_params)}


def _strict_trend_ok(zs_list, last_zs, direction: int, index: int, segments) -> bool:
    """Wave 3：趋势前置（C-8.7 的 a+A+b+B+c 前提）。

    - 最后一个中枢必须属于一段趋势（≥2 个同向中枢）；
    - 趋势方向与信号方向一致；
    - b(index-2) 与 c(index) 都不得落在任何中枢内部。
    """
    from .trend import classify_trends

    try:
        trends = classify_trends(zs_list)
    except Exception:  # noqa: BLE001 - 结构不完整时按“非趋势”处理
        return False
    trend = next((t for t in trends if last_zs in t.zs_list), None)
    if trend is None or trend.zs_count < 2:
        return False
    want = "下跌" if direction < 0 else "上涨"
    if trend.kind != want:
        return False
    for seg_index in (index - 2, index):
        if any(
            getattr(z, "start_index", getattr(z, "end_index", -1)) <= seg_index
            <= getattr(z, "end_index", -1)
            for z in zs_list
        ):
            return False
    return True


def _b3_strength(zs: ZS, leave, pull) -> float:
    """B3 强度：离开幅度 + 回抽距离中枢上沿的比例。"""
    height = max(zs.height, 1e-9)
    leave_ratio = min(abs(leave.high - zs.zg) / height, 1.0)
    pull_ratio = min(abs(pull.low - zs.zg) / height, 1.0)
    return 0.5 * leave_ratio + 0.5 * pull_ratio


def _index_of(segments: Sequence, dt: datetime) -> Optional[int]:
    for i, seg in enumerate(segments):
        if getattr(seg, "edt", None) == dt:
            return i
    return None
