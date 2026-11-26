"""ChanVPA 单标的编排：取数 → 结构 → 量价 → B2 评分 → 信号对象。

职责边界：只做**编排与装配**；取数在 ``QAFetch/chanvpa``，结构在
``QAIndicator/chan``，量价特征在 ``QAIndicator/vpa``，评分在
``QAIndicator/chanvpa/scoring``。本模块不写库、不下单、不接 HTTP。

口径
----
- 价格基准：canonical QFQ；量：股；
- 只使用 ``as_of`` 及以前的已完成 bar；
- 只输出 ``dt_confirm <= as_of`` 的 B2；未确认信号不出现在结果里；
- 无候选时返回 ``completed`` + 空列表 + 说明，不伪造信号。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional, Sequence

from QUANTAXIS.QAData.chanvpa.bars import frame_fingerprint, to_raw_bars
from QUANTAXIS.QAData.vpa.validation import prepare_bars
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
from QUANTAXIS.QAIndicator.chan.params import ChanParams
from QUANTAXIS.QAIndicator.chanvpa.context import build_trend_context
from QUANTAXIS.QAIndicator.chanvpa.legs import LegProfile, build_leg_profile
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams
from QUANTAXIS.QAIndicator.chanvpa.score_system import build_score_system
from QUANTAXIS.QAIndicator.chanvpa.score_system_params import ScoreSystemParams
from QUANTAXIS.QAIndicator.chanvpa.scoring import B2Inputs, build_b2_signal
from QUANTAXIS.QAIndicator.vpa.features import calculate_features
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters

from .contracts import ChanVpaRunContext
from .phase_store import PhaseStore
from QUANTAXIS.QAIndicator.chan.signals import Signal

from .signal_store import SignalStore
from .stream import collect_ever_confirmed, merge_ever_confirmed
from .vpa_events import build_observations

__all__ = ["ChanVpaAnalysis", "ChanVpaStrategy", "analysis_payload", "locate_b2_legs"]


@dataclass(frozen=True)
class ChanVpaAnalysis:
    """一次单标的分析结果（不含运行记录，保存由后续仓储负责）。"""

    status: str
    security_id: str
    name: Optional[str]
    as_of_date: date
    signals: tuple[dict[str, Any], ...]
    notes: tuple[str, ...]
    meta: dict[str, Any]
    #: 内部证据（不参与序列化）：供洞察复用同一份结构/行情。
    chan_result: Any = None
    bars: tuple[Any, ...] = ()
    features: Any = None
    observations: tuple[Any, ...] = ()


def _restore_signal(entry: dict[str, Any]) -> Signal:
    return Signal(
        uid=str(entry["uid"]),
        type=str(entry["type"]),
        direction=int(entry.get("direction", 1)),
        freq="D",
        dt=datetime.fromisoformat(str(entry["dt"])),
        price_trigger=float(entry.get("price_trigger") or 0.0),
        price_invalidate=float(entry.get("price_invalidate") or 0.0),
        strength=float(entry.get("strength") or 0.0),
        grade=str(entry.get("grade") or ""),
        evidence=entry.get("evidence") or {},
        dt_confirm=datetime.fromisoformat(str(entry["dt_confirm"])),
    )


def _signal_entry(signal: Any) -> dict[str, Any]:
    return {
        "uid": signal.uid,
        "type": signal.type,
        "direction": signal.direction,
        "dt": signal.dt.isoformat(),
        "dt_confirm": signal.dt_confirm.isoformat() if signal.dt_confirm else None,
        "price_trigger": signal.price_trigger,
        "price_invalidate": signal.price_invalidate,
        "strength": signal.strength,
        "grade": signal.grade,
        "evidence": {key: signal.evidence.get(key)
                     for key in ("b1_uid", "zs_uid", "obs", "stored")
                     if key in (signal.evidence or {})},
    }


def _structure_summary(analysis: ChanVpaAnalysis) -> dict[str, Any] | None:
    result = analysis.chan_result
    if result is None:
        return None
    last_zs = result.zs_list[-1] if result.zs_list else None
    close = analysis.meta.get("last_close")
    position = None
    if last_zs is not None and close is not None:
        if close > last_zs.zg:
            position = "above"
        elif close < last_zs.zd:
            position = "below"
        else:
            position = "inside"
    counts: dict[str, int] = {}
    for signal in result.signals:
        counts[signal.type] = counts.get(signal.type, 0) + 1
    return {
        "trend": getattr(result.trends[-1], "kind", None) if result.trends else None,
        "zs_count": len(result.zs_list),
        "bi_count": len(result.bis),
        "xd_count": len(result.xds),
        "position": position,
        "last_zs": None if last_zs is None else {
            "zg": round(float(last_zs.zg), 4),
            "zd": round(float(last_zs.zd), 4),
            "level": int(last_zs.level),
            "sdt": last_zs.sdt.date().isoformat(),
            "edt": last_zs.edt.date().isoformat(),
        },
        "signal_counts": counts,
    }


def analysis_payload(analysis: ChanVpaAnalysis) -> dict[str, Any]:
    """对外序列化（不含内部结构对象），CLI 与 HTTP 共用。"""
    meta = analysis.meta
    return {
        "status": analysis.status,
        "security_id": analysis.security_id,
        "name": analysis.name,
        "as_of_date": analysis.as_of_date.isoformat(),
        "window": [meta.get("first_date"), meta.get("last_date")],
        "analysis_window_days": meta.get("analysis_window_days"),
        "bars": meta.get("bars"),
        "signals": list(analysis.signals),
        "structure": _structure_summary(analysis),
        "score_system": meta.get("score_system"),
        "notes": list(analysis.notes),
        "meta": {
            key: meta.get(key)
            for key in ("snapshot_id", "snapshot_kind", "coverage", "structure_price_basis",
                        "volume_unit", "chan_params_hash", "chanvpa_params_hash",
                        "vpa_params_hash", "series_fingerprint", "historical_pit_verified",
                        "last_close")
        },
    }


def locate_b2_legs(
    bis: Sequence[Any], confirm_day: date
) -> tuple[Optional[Any], Optional[Any], Optional[Any], int]:
    """定位回调笔、前一段上涨笔与更早的回调笔。

    返回 ``(pullback_bi, up_bi, prior_pullback_bi, up_leg_count)``；
    只用 ``edt <= confirm_day`` 的笔，避免把确认日之后才完成的笔算进来。
    """
    usable = [bi for bi in bis if bi.edt.date() <= confirm_day]
    pullback_index = None
    for index in range(len(usable) - 1, -1, -1):
        if usable[index].direction < 0:
            pullback_index = index
            break
    if pullback_index is None:
        return None, None, None, 0

    pullback = usable[pullback_index]
    up_bi = usable[pullback_index - 1] if pullback_index >= 1 else None
    if up_bi is not None and up_bi.direction <= 0:
        up_bi = None
    up_leg_count = sum(1 for bi in usable[:pullback_index] if bi.direction > 0)

    prior_pullback = None
    for index in range(pullback_index - 1, -1, -1):
        if usable[index].direction < 0:
            prior_pullback = usable[index]
            break
    return pullback, up_bi, prior_pullback, up_leg_count


class ChanVpaStrategy:
    """B2 单股分析入口（纯计算 + 只读输入）。"""

    def __init__(
        self,
        *,
        params: ChanVpaParams,
        vpa_parameters: VPAParameters,
        chan_params: Optional[ChanParams] = None,
        code_version: str = "chanvpa-phase1",
        system_params: Optional[ScoreSystemParams] = None,
        phase_store: Optional[PhaseStore] = None,
        stream_confirmed: bool = True,
        signal_store: Optional[SignalStore] = None,
    ) -> None:
        params.validate()
        self.params = params
        self.vpa_parameters = vpa_parameters
        self.chan_params = chan_params or ChanParams()
        self.code_version = code_version
        self.system_params = system_params or ScoreSystemParams.load()
        self.phase_store = phase_store if phase_store is not None else PhaseStore()
        self.stream_confirmed = stream_confirmed
        self.signal_store = signal_store if signal_store is not None else SignalStore()

    # ------------------------------------------------------------------
    def analyze(self, loaded: Any, context: ChanVpaRunContext) -> ChanVpaAnalysis:
        """分析单只证券；输入证据不足时抛 ``InputUnavailable`` 由调用方落状态。"""
        context.validate()
        bars_frame = prepare_bars(context, loaded.stock, self.vpa_parameters)
        raw_bars = to_raw_bars(bars_frame, security_id=loaded.security_id)
        chan_result = ChanEngine(self.chan_params).analyze(
            raw_bars,
            symbol=loaded.security_id.replace(":", ""),
            freq="D",
        )
        window_start = raw_bars[0].dt.date()
        stored = SignalStore.within_window(
            self.signal_store.load(loaded.security_id), window_start, context.as_of_date)
        merge_ever_confirmed(chan_result, [_restore_signal(item) for item in stored])
        if self.stream_confirmed:
            extra = collect_ever_confirmed(
                raw_bars, params=self.chan_params, as_of=context.as_of_date)
            merge_ever_confirmed(chan_result, extra)
        self.signal_store.record(loaded.security_id, [
            _signal_entry(signal) for signal in chan_result.signals
            if signal.dt_confirm is not None
            and window_start <= signal.dt_confirm.date() <= context.as_of_date
        ])
        features = calculate_features(bars_frame, self.vpa_parameters)
        observations = build_observations(features, self.vpa_parameters)
        trend = build_trend_context(features, self.params)
        index_by_date = {
            day: index for index, day in enumerate(features["date"])
        }

        base_payload = self._payload(loaded, context, bars_frame, chan_result)
        signals: list[dict[str, Any]] = []
        notes: list[str] = []
        for signal in chan_result.signals:
            if signal.type != "B2" or signal.direction <= 0:
                continue
            if signal.dt_confirm is None:
                continue
            confirm_day = signal.dt_confirm.date()
            if confirm_day > context.as_of_date:
                continue
            confirm_index = index_by_date.get(confirm_day)
            if confirm_index is None:
                notes.append(f"确认日 {confirm_day} 不在特征序列中，已跳过")
                continue

            pullback_bi, up_bi, prior_bi, up_leg_count = locate_b2_legs(
                chan_result.bis, confirm_day
            )
            if up_bi is None:
                notes.append(f"{confirm_day} 的二买缺少前一段上涨笔，已跳过")
                continue
            try:
                up_leg = build_leg_profile(up_bi, features, index_by_date)
            except ValueError as exc:
                notes.append(f"{confirm_day} 上涨笔不可用：{exc}")
                continue
            pullback_leg: Optional[LegProfile] = None
            prior_leg: Optional[LegProfile] = None
            if pullback_bi is not None:
                try:
                    pullback_leg = build_leg_profile(pullback_bi, features, index_by_date)
                except ValueError as exc:
                    notes.append(f"{confirm_day} 回调笔不可用：{exc}")
            if prior_bi is not None:
                try:
                    prior_leg = build_leg_profile(prior_bi, features, index_by_date)
                except ValueError:
                    prior_leg = None

            parent = _parent_signal(chan_result.signals, signal)
            advance_low, advance_high = _advance_range(features, parent, confirm_day)
            inputs = B2Inputs(
                signal=signal,
                parent=parent,
                as_of=context.as_of_date,
                features=features,
                confirm_index=confirm_index,
                up_leg=up_leg,
                pullback_leg=pullback_leg,
                prior_pullback_leg=prior_leg,
                up_leg_count=up_leg_count,
                observations=observations,
                trend=trend,
                advance_low=advance_low,
                advance_high=advance_high,
            )
            signals.append(build_b2_signal(
                inputs,
                self.params,
                security_id=loaded.security_id,
                name=loaded.name,
                security_payload=base_payload,
            ))

        signals.sort(key=lambda item: (item["as_of_date"], item["score_total"]), reverse=True)
        statuses = {item["status"] for item in signals}
        status = "partial" if "partial" in statuses else "completed"
        if not signals:
            notes.append("窗口内没有已确认的 B2 信号（未确认信号不计入）")
        payload = dict(base_payload)
        score_system = build_score_system(
            chan_result, features, raw_bars, observations,
            context.as_of_date, self.system_params)
        current_phase = (score_system.get("gates") or {}).get("phase")
        previous = self.phase_store.previous(loaded.security_id, context.as_of_date)
        if previous is None:
            score_system["phase_change"] = {
                "previous_as_of": None, "previous_phase": None, "previous_label": None,
                "previous_composite": None, "changed": False, "direction": "none",
                "current_phase": current_phase,
                "current_label": (score_system.get("gates") or {}).get("phase_label"),
            }
        else:
            previous_phase = previous.get("phase")
            if current_phase is None or previous_phase is None:
                direction = "unknown"
            elif current_phase > previous_phase:
                direction = "advance"
            elif current_phase < previous_phase:
                direction = "regress"
            else:
                direction = "stay"
            score_system["phase_change"] = {
                "previous_as_of": previous.get("as_of"),
                "previous_phase": previous_phase,
                "previous_label": previous.get("phase_label"),
                "previous_composite": previous.get("composite"),
                "changed": previous_phase != current_phase,
                "direction": direction,
                "current_phase": current_phase,
                "current_label": (score_system.get("gates") or {}).get("phase_label"),
            }
        self.phase_store.record(loaded.security_id, context.as_of_date, {
            "phase": current_phase,
            "phase_label": (score_system.get("gates") or {}).get("phase_label"),
            "composite": score_system.get("composite"),
            "decision": (score_system.get("gates") or {}).get("decision"),
        })
        payload["score_system"] = score_system
        return ChanVpaAnalysis(
            status=status,
            security_id=loaded.security_id,
            name=loaded.name,
            as_of_date=context.as_of_date,
            signals=tuple(signals),
            notes=tuple(notes),
            meta=payload,
            chan_result=chan_result,
            bars=tuple(raw_bars),
            features=features,
            observations=observations,
        )

    # ------------------------------------------------------------------
    def _payload(
        self,
        loaded: Any,
        context: ChanVpaRunContext,
        bars_frame: Any,
        chan_result: Any,
    ) -> dict[str, Any]:
        return {
            "strategy_id": context.strategy_id,
            "code_version": self.code_version,
            "as_of_date": context.as_of_date.isoformat(),
            "decision_time": context.decision_time.isoformat(),
            "structure_price_basis": "qfq",
            "volume_unit": "shares",
            "snapshot_id": loaded.meta.get("snapshot_id"),
            "snapshot_kind": loaded.meta.get("snapshot_kind"),
            "coverage": loaded.meta.get("coverage"),
            "bars": int(len(bars_frame)),
            "first_date": bars_frame["date"].iloc[0].isoformat(),
            "last_date": bars_frame["date"].iloc[-1].isoformat(),
            "last_close": float(bars_frame["close"].iloc[-1]),
            "series_fingerprint": frame_fingerprint(bars_frame)[:16],
            "chan_params_hash": chan_result.params_hash,
            "chanvpa_params_hash": self.params.params_hash(),
            "vpa_params_hash": self.vpa_parameters.hash,
            "analysis_window_days": self.params.analysis_window_days,
            "historical_pit_verified": False,
        }


def _advance_range(
    features: Any, parent: Any | None, confirm_day: date
) -> tuple[Optional[float], Optional[float]]:
    """前期上涨段区间：自一买观察日到确认日的最低/最高价。

    缺失一买时返回 ``(None, None)``，由评分层退回最后一笔。
    """
    if parent is None:
        return None, None
    start_day = parent.dt.date()
    window = features.loc[
        (features["date"] >= start_day) & (features["date"] <= confirm_day)
    ]
    if window.empty:
        return None, None
    return float(window["low"].min()), float(window["high"].max())


def _parent_signal(signals: Sequence[Any], signal: Any) -> Optional[Any]:
    uid = (getattr(signal, "evidence", {}) or {}).get("b1_uid")
    if not uid:
        return None
    for item in signals:
        if getattr(item, "uid", "") == uid:
            return item
    return None
