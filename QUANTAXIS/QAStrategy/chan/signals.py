"""缠论信号 → 信号消息（``QAStrategy/chan`` 职责内的转换）。

只读：用 ``QAFetch.chan.loader.DailyBarLoader`` 读取原始日线，用
``QAIndicator.chan.engine.ChanEngine`` 计算结构；不写库、不下单。

口径
----
- 数据日：最后**完整**交易日（``latest_complete_trade_date``）；
- 结构窗口：近 ``lookback_days``（默认 730）天原始价，与 ``/chan/rank`` 一致；
- 投递窗口：已确认信号看 ``confirmed_on`` 落在最近 ``lookback_bars`` 根 bar 内；
  待确认信号看 ``observed_on`` 落在最近 ``pending_bars`` 根 bar 内；
- 数据日当天没有信号时不补造，``as_of`` 与 ``signal_date`` 分开记录。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from ..signals.contracts import CATALOG

__all__ = ["ChanSignalAnalyzer", "build_messages", "SIGNAL_LABELS"]

SIGNAL_LABELS = CATALOG["chan"]["types"]
STAGE_LABELS = {
    "startup": "启动", "main_up": "主升", "pullback": "回抽",
    "divergence": "背驰段", "unclear": "不明确",
}


class ChanSignalAnalyzer:
    """按最后完整交易日重算指定证券的日线缠论信号（只读、可注入测试桩）。"""

    def __init__(self, *, loader_factory: Optional[Callable[[], Any]] = None,
                 engine_factory: Optional[Callable[[str], Any]] = None,
                 lookback_days: int = 730, environment: str = "dev",
                 adjust: str = "qfq") -> None:
        self.lookback_days = int(lookback_days)
        self.environment = environment
        if adjust not in ("raw", "qfq"):
            raise ValueError("adjust 仅支持 raw/qfq")
        self.adjust = adjust
        self._loader_factory = loader_factory
        self._engine_factory = engine_factory

    # ------------------------------------------------------------------ loading
    def _loader(self):
        if self._loader_factory is not None:
            return self._loader_factory()
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader

        return DailyBarLoader(environment=self.environment)

    def _engine(self, basis: str):
        if self._engine_factory is not None:
            return self._engine_factory(basis)
        from QUANTAXIS.QAIndicator.chan.engine import ChanEngine
        from QUANTAXIS.QAIndicator.chan.params import ChanParams

        return ChanEngine(ChanParams(zs_basis=basis))

    @staticmethod
    def _pairs(security_ids: Iterable[str]) -> List[tuple]:
        pairs = []
        for security_id in security_ids:
            market, _, code = str(security_id).partition(":")
            if market and code:
                pairs.append((market, code))
        return pairs

    # ------------------------------------------------------------------ analyze
    def analyze(self, security_ids: Sequence[str], *, as_of: str, basis: str = "bi",
                lookback_bars: int = 10, pending_bars: int = 5) -> Dict[str, Any]:
        """返回 ``{"as_of", "basis", "status", "items": {sid: analysis}, "notes"}``。"""
        ids = [str(item) for item in security_ids]
        result: Dict[str, Any] = {
            "as_of": as_of, "basis": basis, "status": "available",
            "items": {}, "notes": [],
        }
        if not ids:
            result["status"] = "skipped"
            result["notes"].append("没有需要计算的证券（持仓/自选为空）")
            return result

        loader = self._loader()
        try:
            start = (date.fromisoformat(as_of) - timedelta(days=self.lookback_days)).isoformat()
            try:
                if self.adjust == "raw":
                    batch = loader.load_batch(self._pairs(ids), start, as_of)
                else:
                    batch = {}
                    for market, code in self._pairs(ids):
                        try:
                            batch[f"{market}{code}"] = loader.load(
                                code, start, as_of, market=market, adjust=self.adjust)
                        except Exception:  # 单只缺失由下方统一标记 unavailable
                            continue
            except Exception as exc:  # noqa: BLE001 - 读取失败必须显式回执
                result["status"] = "unavailable"
                result["notes"].append(f"批量读取日线失败：{type(exc).__name__}: {exc}")
                return result
        finally:
            close = getattr(loader, "close", None)
            if callable(close):
                close()

        # ``load_batch`` 以 ``SH600000``（无冒号）为键；这里统一成 ``SH:600000``。
        normalized = {}
        for key, bars in (batch or {}).items():
            text = str(key)
            normalized[text if ":" in text else f"{text[:2]}:{text[2:]}"] = bars
        batch = normalized

        engine = self._engine(basis)
        failures: List[str] = []
        for security_id in ids:
            bars = batch.get(security_id)
            if not bars:
                result["items"][security_id] = {
                    "status": "unavailable", "notes": ["日线未采集或窗口内无数据"]}
                failures.append(security_id)
                continue
            for index, bar in enumerate(bars):
                bar.idx = index
            try:
                analysis = engine.analyze(bars, symbol=security_id, freq="D")
            except Exception as exc:  # noqa: BLE001 - 单只失败不拖垮整批
                result["items"][security_id] = {
                    "status": "failed", "notes": [f"结构计算失败：{type(exc).__name__}"]}
                failures.append(security_id)
                continue
            result["items"][security_id] = self._describe(
                analysis, bars, as_of=as_of, lookback_bars=int(lookback_bars),
                pending_bars=int(pending_bars))
        if failures:
            result["status"] = "partial"
            result["notes"].append(f"{len(failures)} 只证券无可用结构：{', '.join(failures[:10])}")
        return result

    @staticmethod
    def _describe(analysis: Any, bars: Sequence[Any], *, as_of: str,
                  lookback_bars: int, pending_bars: int) -> Dict[str, Any]:
        index_by_date = {bar.dt.date().isoformat(): index for index, bar in enumerate(bars)}
        last_index = len(bars) - 1
        last_close = float(bars[-1].close)
        signals = []
        for signal in getattr(analysis, "signals", []) or []:
            # 失效/过期信号不进入消息投递：避免把历史买点当成当前信号。
            if getattr(signal, "status", None) in ("invalidated", "expired"):
                continue
            confirmed = getattr(signal, "dt_confirm", None)
            observed = getattr(signal, "dt", None)
            if confirmed is not None:
                confirmed_on = confirmed.date().isoformat()
                index = index_by_date.get(confirmed_on)
                if index is None or last_index - index > lookback_bars:
                    continue
                state = "confirmed"
            else:
                if observed is None:
                    continue
                confirmed_on = None
                index = index_by_date.get(observed.date().isoformat())
                if index is None or last_index - index > pending_bars:
                    continue
                state = "pending"
            evidence = getattr(signal, "evidence", {}) or {}
            obs = evidence.get("obs") or {}
            signals.append({
                "uid": getattr(signal, "uid", ""),
                "type": getattr(signal, "type", ""),
                "direction": "bullish" if getattr(signal, "direction", 0) > 0 else "bearish",
                "state": state,
                "observed_on": observed.date().isoformat() if observed else None,
                "confirmed_on": confirmed_on,
                "price_trigger": round(float(getattr(signal, "price_trigger", 0.0)), 4),
                "price_invalidate": round(float(getattr(signal, "price_invalidate", 0.0)), 4),
                "strength": round(float(getattr(signal, "strength", 0.0)), 6),
                "grade": getattr(signal, "grade", ""),
                "stage": (obs.get("trend_stage") or {}).get("stage"),
                "below_zero": (obs.get("zero_axis") or {}).get("below_zero"),
                "touched": (obs.get("pullback_zero") or {}).get("touched"),
            })
        signals.sort(key=lambda item: (item["observed_on"] or "", item["type"]))
        return {
            "status": "available",
            "as_of": as_of,
            "close": round(last_close, 4),
            "bars": len(bars),
            "params_hash": getattr(analysis, "params_hash", ""),
            "signals": signals,
            "notes": [],
        }


def _severity(direction: str, state: str, scope: str) -> str:
    if direction == "bearish":
        if state == "confirmed" or scope == "position":
            return "critical"
        return "warning"
    return "warning" if state == "pending" else "info"


def build_messages(security_id: str, analysis: Mapping[str, Any], *,
                   name: str, scope: str, as_of: str,
                   basis: str = "bi") -> List[Any]:
    """把单只证券的结构分析转换为信号消息。"""
    from ..signals.contracts import SignalMessage

    messages: List[Any] = []
    if analysis.get("status") != "available":
        return messages
    held = scope == "position"
    for signal in analysis.get("signals") or []:
        signal_type = str(signal.get("type") or "")
        label = SIGNAL_LABELS.get(signal_type)
        if not label:
            continue
        state = str(signal.get("state") or "")
        direction = str(signal.get("direction") or "neutral")
        state_label = "已确认" if state == "confirmed" else "待确认"
        date_text = signal.get("confirmed_on") or signal.get("observed_on") or as_of
        stage = STAGE_LABELS.get(str(signal.get("stage") or ""), "")
        title = f"缠论{label} {signal_type} {state_label}"
        if held and direction == "bearish":
            title += "（持仓）"
        summary = (
            f"{date_text} 日线{state_label}{'看多' if direction == 'bullish' else '看空'}，"
            f"收盘 {analysis.get('close')}，触发价 {signal.get('price_trigger')}，"
            f"失效价 {signal.get('price_invalidate')}"
            + (f"，走势阶段 {stage}" if stage else "")
            + ("；该证券在持仓中，先核对失效价与仓位约束。" if held else "；研究信号，不构成交易指令。")
        )
        messages.append(SignalMessage(
            channel="chan",
            signal_type=signal_type,
            scope=scope,
            security_id=security_id,
            name=name,
            as_of=as_of,
            observed_on=signal.get("observed_on"),
            confirmed_on=signal.get("confirmed_on"),
            severity=_severity(direction, state, scope),
            direction=direction,
            title=title,
            summary=summary,
            metrics={
                "close": analysis.get("close"),
                "price_trigger": signal.get("price_trigger"),
                "price_invalidate": signal.get("price_invalidate"),
                "strength": signal.get("strength"),
                "grade": signal.get("grade"),
                "stage": signal.get("stage"),
                "below_zero": signal.get("below_zero"),
                "touched": signal.get("touched"),
                "state": state,
                "bars": analysis.get("bars"),
            },
            link=f"/strategies/chan?security={security_id}",
            source={"channel": "chan", "basis": basis,
                    "params_hash": analysis.get("params_hash"),
                    "signal_uid": signal.get("uid")},
        ))
    return messages
