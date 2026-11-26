"""0 轴观测层（obs-v1）：只读度量，不参与任何判定。

对应 ``doc/chan/01-spec-v0.1.md`` C-8.15「0 轴与回拉观测口径（仅观测）」。

设计约束（评审结论，逐条落实）
--------------------------------
1. **只观测、不判定**：本模块的返回值只写入 ``Signal.evidence["obs"]``，
   ``strength`` / ``grade`` / 是否产出信号全部由 :mod:`signals` 原有逻辑决定。
   因此观测参数放在独立的 :class:`ObservationParams`，不进 ``ChanParams``，
   也不进 ``params_hash``（``params_hash`` 由 ``asdict`` 全字段序列化，
   放进 ``ChanParams`` 会改变全部 ``SIG-`` uid）。
2. **主判据是「是否触及 0 轴」**：陈秋明《图解缠论》以“走势中至少一次
   MACD 黄白线回抽零轴”定义本级别走势；原文对“回拉”只给定性描述
   （“一般会回拉到 0 轴附近”“不能过多”），没有数值门槛。所以
   ``touched`` / ``cross_count`` 是语义口径，``ratio`` 仅作展示与排序，
   并标注为工程阈值。
3. **比值口径不做 time-invariant 承诺**：``min|DIF| / 参考峰值`` 会随段
   变长天然变小，因此不用于判定，只用于描述。
4. **分母退化必须显式**：参考峰值相对全序列峰值过小时返回
   ``unavailable``，不得把“两段都没力度”伪造成“回拉到位”。
5. **无前视**：所有函数只接受「截至某索引」的切片；``reclaim_zero`` 以
   ``dt_confirm`` 所在 bar 为右端点，不读取之后的 K 线。
6. **缺失与 0 不同**：不可计算时为 ``None`` + ``status="unavailable"``，
   不得返回 ``False`` 或 ``0``。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Sequence

__all__ = [
    "OBSERVATION_VERSION",
    "ObservationParams",
    "observation_hash",
    "zero_axis",
    "pullback_zero",
    "last_leg_vs_first_leg",
    "reclaim_zero",
    "trend_stage",
    "observation_payload",
]

OBSERVATION_VERSION = "obs-v1"

_STAGE_LABELS = ("startup", "main_up", "pullback", "divergence", "unclear")


@dataclass(frozen=True)
class ObservationParams:
    """观测口径参数（**不进入** ``params_hash``）。

    ``zero_touch_ratio``：``|DIF| <= ratio * 参考峰值`` 视为“触及 0 轴”。
    这是工程阈值，不是原文口径；原文只有“回拉到 0 轴附近”的定性描述。
    """

    zero_touch_ratio: float = 0.10
    #: 参考峰值低于「全序列峰值 × 该比例」时视为分母退化
    peak_denominator_min_ratio: float = 0.05
    #: 段内少于该根数时不判 ``touched``（样本不足）
    segment_min_bars: int = 3
    #: ``reclaim_zero`` 向前搜索“首次上穿 0 轴”的最大 bar 数
    reclaim_lookback: int = 120
    #: 面积比守卫：分母段面积低于该值视为不可比
    area_eps: float = 1e-9

    def validate(self) -> None:
        if not (0.0 < self.zero_touch_ratio < 1.0):
            raise ValueError("zero_touch_ratio 必须在 (0, 1) 内")
        if not (0.0 <= self.peak_denominator_min_ratio < 1.0):
            raise ValueError("peak_denominator_min_ratio 必须在 [0, 1) 内")
        if self.segment_min_bars < 1:
            raise ValueError("segment_min_bars 必须 >= 1")
        if self.reclaim_lookback < 1:
            raise ValueError("reclaim_lookback 必须 >= 1")
        if self.area_eps <= 0:
            raise ValueError("area_eps 必须为正")

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def observation_hash(self) -> str:
        raw = json.dumps(
            {key: (round(v, 6) if isinstance(v, float) else v)
             for key, v in self.to_dict().items()},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


DEFAULT_OBSERVATION = ObservationParams()


def observation_hash(params: Optional[ObservationParams] = None) -> str:
    """观测口径哈希（与 ``params_hash`` 相互独立）。"""
    return (params or DEFAULT_OBSERVATION).observation_hash()


def _round(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 6)


def _sign(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _cross_count(values: Sequence[float]) -> int:
    """正负切换次数（0 视为延续原符号，不单独计一次穿越）。"""
    count = 0
    prev = 0
    for value in values:
        sign = _sign(float(value))
        if sign == 0:
            continue
        if prev != 0 and sign != prev:
            count += 1
        prev = sign
    return count


def zero_axis(
    dif: Sequence[float],
    dea: Sequence[float],
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """某段的 0 轴状态（只描述，不判定）。

    返回 ``status/bars/dif_end/dea_end/below_zero/cross_count/dif_min/dif_max``。
    段为空时返回 ``status="unavailable"`` 且各数值为 ``None``。
    """
    params = params or DEFAULT_OBSERVATION
    window_dif = [float(v) for v in dif]
    window_dea = [float(v) for v in dea]
    if not window_dif:
        return {
            "status": "unavailable",
            "bars": 0,
            "dif_end": None,
            "dea_end": None,
            "below_zero": None,
            "cross_count": None,
            "dif_min": None,
            "dif_max": None,
        }
    dif_end = window_dif[-1]
    # 允许 dif/dea 长度不一致的调用方：只取能对齐的末值
    dea_end = window_dea[-1] if window_dea else None
    return {
        "status": "ok",
        "bars": len(window_dif),
        "dif_end": _round(dif_end),
        "dea_end": _round(dea_end),
        "below_zero": bool(dif_end < 0),
        "cross_count": _cross_count(window_dif),
        "dif_min": _round(min(window_dif)),
        "dif_max": _round(max(window_dif)),
    }


def pullback_zero(
    seg_dif: Sequence[float],
    ref_dif: Sequence[float],
    series_peak: float,
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """中枢是否把黄白线回拉到 0 轴附近（``touched`` 为主口径）。

    - ``seg_dif``：回拉窗口（前一中枢/连接段）的 DIF 切片；
    - ``ref_dif``：参考段（同向前一段）的 DIF 切片，用于确定力度尺度；
    - ``series_peak``：截至当前段的 ``max|DIF|``，用于识别分母退化。
    """
    params = params or DEFAULT_OBSERVATION
    window = [float(v) for v in seg_dif]
    ref = [abs(float(v)) for v in ref_dif]
    if len(window) < params.segment_min_bars or not ref:
        return {
            "status": "unavailable",
            "reason": "segment_too_short" if window else "empty_window",
            "bars": len(window),
            "touched": None,
            "cross_count": None,
            "min_abs_dif": None,
            "ref_peak": None,
            "ratio": None,
            "denominator_source": None,
        }

    ref_peak = max(ref)
    floor = abs(float(series_peak)) * params.peak_denominator_min_ratio
    if ref_peak <= 0 or ref_peak < floor:
        return {
            "status": "unavailable",
            "reason": "weak_denominator",
            "bars": len(window),
            "touched": None,
            "cross_count": None,
            "min_abs_dif": _round(min(abs(v) for v in window)),
            "ref_peak": _round(ref_peak),
            "ratio": None,
            "denominator_source": "weak_denominator",
        }

    min_abs = min(abs(v) for v in window)
    return {
        "status": "ok",
        "reason": None,
        "bars": len(window),
        # 主口径：段内至少一次把 |DIF| 压到参考峰值的 zero_touch_ratio 以内
        "touched": bool(min_abs <= params.zero_touch_ratio * ref_peak),
        "cross_count": _cross_count(window),
        "min_abs_dif": _round(min_abs),
        "ref_peak": _round(ref_peak),
        # 仅展示/排序：随段变长天然变小，不参与判定
        "ratio": _round(min_abs / ref_peak),
        "denominator_source": "ref_segment",
    }


def last_leg_vs_first_leg(
    c_force,
    a_force,
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """``c`` 段相对趋势起始段的力度比（对照口径，非第 24 课 C/A）。

    原文 ``a+A+b+B+c`` 中的 ``a`` 可以是跳空缺口，此时面积趋 0，
    比值无意义 → 返回 ``unavailable``，不得输出 inf/NaN。
    """
    params = params or DEFAULT_OBSERVATION
    a_area = float(getattr(a_force, "area", 0.0) or 0.0)
    c_area = float(getattr(c_force, "area", 0.0) or 0.0)
    if a_area <= params.area_eps:
        return {
            "status": "unavailable",
            "reason": "weak_a_segment",
            "ratio_avg_force": None,
            "ratio_area": None,
            "c_area": _round(c_area),
            "a_area": _round(a_area),
            "note": "a 段面积趋 0（可能为跳空），比值不可比",
        }
    a_avg = float(getattr(a_force, "avg_force", 0.0) or 0.0)
    c_avg = float(getattr(c_force, "avg_force", 0.0) or 0.0)
    return {
        "status": "ok",
        "reason": None,
        "ratio_avg_force": _round(c_avg / a_avg) if a_avg > 0 else None,
        "ratio_area": _round(c_area / a_area),
        "c_area": _round(c_area),
        "a_area": _round(a_area),
        "note": "对照口径（陈秋明/鲍迪克经验口径），非第 24 课 C/A",
    }


def reclaim_zero(
    dif: Sequence[float],
    index: int,
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """第二类买点的「第一次上 0 轴后回抽确认」（PIT：只读到 ``index``）。

    ``index`` 必须是 ``dt_confirm`` 所在 bar 的索引，禁止传入段末之后的位置。
    """
    params = params or DEFAULT_OBSERVATION
    if index < 0 or index >= len(dif):
        return {
            "status": "unavailable",
            "reason": "index_out_of_range",
            "crossed_up": None,
            "cross_index": None,
            "bars_since_cross": None,
            "pullback_min_abs": None,
            "confirmed": None,
        }

    window = [float(v) for v in dif[: index + 1]]
    start = max(0, len(window) - 1 - params.reclaim_lookback)
    for i in range(len(window) - 1, start, -1):
        if window[i - 1] <= 0 < window[i]:
            after = window[i:]
            peak = max(abs(v) for v in window) or 0.0
            min_abs = min(abs(v) for v in after)
            return {
                "status": "ok",
                "reason": None,
                "crossed_up": True,
                "cross_index": i,
                "bars_since_cross": len(window) - 1 - i,
                "pullback_min_abs": _round(min_abs),
                "confirmed": bool(
                    peak > 0 and min_abs <= params.zero_touch_ratio * peak
                ),
            }
    return {
        "status": "ok",
        "reason": "no_up_cross",
        "crossed_up": False,
        "cross_index": None,
        "bars_since_cross": None,
        "pullback_min_abs": None,
        "confirmed": False,
    }


def trend_stage(
    dif: Sequence[float],
    dea: Sequence[float],
    hist: Sequence[float],
    segment_force_pairs: Sequence[Dict[str, object]],
    index: int,
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """走势阶段（对第 25 课「标准两中枢上涨」的五段式近似）。

    ``segment_force_pairs``：按时间顺序的 ``{"direction", "area", "avg_force",
    "start_pos", "end_pos"}``，只使用 ``end_pos <= index`` 的已完成段。

    输出 ``stage`` ∈ ``startup/main_up/pullback/divergence/unclear``，
    仅为观测与后续排序输入，不参与买卖点判定。
    """
    params = params or DEFAULT_OBSERVATION
    if index < 0 or index >= len(dif):
        return {"status": "unavailable", "reason": "index_out_of_range", "stage": None}

    done = [s for s in segment_force_pairs if int(s.get("end_pos", -1)) <= index]
    if len(done) < 2:
        return {"status": "unavailable", "reason": "segments_too_short", "stage": None}

    dif_now = float(dif[index])
    hist_now = float(hist[index]) if hist else 0.0
    window = [float(v) for v in dif[: index + 1]]
    peak = max(abs(v) for v in window) or 0.0
    touched = peak > 0 and abs(dif_now) <= params.zero_touch_ratio * peak
    crossed_up = window[0] <= 0 < dif_now if window else False

    last = done[-1]
    prev_same = None
    for seg in reversed(done[:-1]):
        if int(seg.get("direction", 0)) == int(last.get("direction", 0)):
            prev_same = seg
            break

    stage = "unclear"
    reason = None
    if prev_same is not None:
        last_area = float(last.get("area", 0.0) or 0.0)
        prev_area = float(prev_same.get("area", 0.0) or 0.0)
        if prev_area > params.area_eps and last_area < prev_area and touched:
            stage = "divergence"
            reason = "area_shrinking_at_zero"
    if stage == "unclear":
        if touched and dif_now > 0:
            stage = "pullback"
            reason = "zero_pullback_above"
        elif crossed_up:
            stage = "startup"
            reason = "cross_up_zero"
        elif dif_now > 0 and hist_now > 0:
            stage = "main_up"
            reason = "positive_momentum"
        else:
            stage = "unclear"
            reason = "no_matching_phase"

    return {
        "status": "ok",
        "reason": reason,
        "stage": stage,
        "label": {
            "startup": "启动",
            "main_up": "主升",
            "pullback": "回抽",
            "divergence": "背驰段",
            "unclear": "不明确",
        }[stage],
    }


def observation_payload(
    *,
    zero: Optional[Dict[str, object]] = None,
    pullback: Optional[Dict[str, object]] = None,
    cross_leg: Optional[Dict[str, object]] = None,
    reclaim: Optional[Dict[str, object]] = None,
    stage: Optional[Dict[str, object]] = None,
    params: Optional[ObservationParams] = None,
) -> Dict[str, object]:
    """组装 ``evidence["obs"]``：统一带版本与口径哈希。"""
    payload: Dict[str, object] = {
        "version": OBSERVATION_VERSION,
        "hash": observation_hash(params),
    }
    if zero is not None:
        payload["zero_axis"] = zero
    if pullback is not None:
        payload["pullback_zero"] = pullback
    if cross_leg is not None:
        payload["last_leg_vs_first_leg"] = cross_leg
    if reclaim is not None:
        payload["reclaim_zero"] = reclaim
    if stage is not None:
        payload["trend_stage"] = stage
    return payload
