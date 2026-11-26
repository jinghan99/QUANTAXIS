"""区间套递归（P2-11）：高级别背驰段逐级降级确认。

原理
----
某级别出现 B1/S1 后，其背驰段 ``c`` 内部若在次级别同样出现同向买卖点，
则买点被“区间套”确认；逐级下降直到最小级别（``min_level``）。

实现说明
--------
- 级别链由调用方提供：``[("D", daily_bars), ("60m", min_bars)]``，**从粗到细**；
- 每一级只在上一级 ``c`` 段的**时间区间**内取 K 线并重跑同一套结构引擎；
- 不做向下拆分（日线拆小时线）——那会生成虚构数据；
- 结果给出每级证据、确认比例与置信度。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional, Sequence, Tuple

from .bars import RawBar
from .engine import ChanResult, analyze
from .params import ChanParams
from .signals import Signal

__all__ = ["NestingStep", "NestingResult", "nested_confirm"]


@dataclass
class NestingStep:
    level: str
    signal_type: Optional[str]
    dt: Optional[datetime]
    price: Optional[float]
    c_sdt: Optional[datetime]
    c_edt: Optional[datetime]
    bars: int


@dataclass
class NestingResult:
    signal_type: str
    confirmed: bool
    levels_checked: int
    levels_confirmed: int
    confidence: float
    steps: List[NestingStep] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "signal_type": self.signal_type,
            "confirmed": self.confirmed,
            "levels_checked": self.levels_checked,
            "levels_confirmed": self.levels_confirmed,
            "confidence": round(self.confidence, 4),
            "steps": [
                {
                    "level": s.level,
                    "signal_type": s.signal_type,
                    "dt": s.dt.isoformat(sep=" ") if s.dt else None,
                    "price": round(s.price, 4) if s.price is not None else None,
                    "c_sdt": s.c_sdt.isoformat(sep=" ") if s.c_sdt else None,
                    "c_edt": s.c_edt.isoformat(sep=" ") if s.c_edt else None,
                    "bars": s.bars,
                }
                for s in self.steps
            ],
            "notes": self.notes,
        }


def _parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return datetime.fromisoformat(value)


def nested_confirm(
    signal: Signal,
    levels: Sequence[Tuple[str, Sequence[RawBar]]],
    params: ChanParams | None = None,
    min_bars: int = 60,
    analyzer: Callable[..., ChanResult] = analyze,
    match_types: Optional[Sequence[str]] = None,
) -> NestingResult:
    """对 ``signal`` 逐级降级确认。

    参数
    ----
    signal : 高级别信号（B1/S1）
    levels : ``[(级别名, K线)]``，按从粗到细排列
    min_bars : 每级至少需要的 K 线数，不足则停止并记 note
    analyzer : 分析函数（测试可注入）
    """
    params = params or ChanParams()
    steps: List[NestingStep] = []
    notes: List[str] = []
    current = signal
    checked = confirmed = 0

    for name, bars in levels:
        ev = current.evidence or {}
        sdt = _parse(ev.get("c_sdt"))
        edt = _parse(ev.get("c_edt"))
        if sdt is None or edt is None:
            notes.append(f"{name}: 缺少 c 段区间，停止降级")
            break

        window = [b for b in bars if sdt <= b.dt <= edt]
        checked += 1
        if len(window) < min_bars:
            steps.append(NestingStep(name, None, None, None, sdt, edt, len(window)))
            notes.append(f"{name}: 区间内仅 {len(window)} 根，低于 {min_bars}")
            break

        for i, b in enumerate(window):
            b.idx = i
        res = analyzer(window, params)
        wanted = tuple(match_types) if match_types else (current.type,)
        matches = [x for x in res.signals if x.type in wanted]
        if not matches:
            steps.append(NestingStep(name, None, None, None, sdt, edt, len(window)))
            notes.append(f"{name}: 区间内无同向 {current.type}")
            break

        best = max(matches, key=lambda x: x.dt)
        steps.append(
            NestingStep(
                name,
                best.type,
                best.dt,
                best.price_trigger,
                _parse((best.evidence or {}).get("c_sdt")),
                _parse((best.evidence or {}).get("c_edt")),
                len(window),
            )
        )
        confirmed += 1
        current = best

    total = len(levels)
    confidence = (confirmed / total) if total else 0.0
    return NestingResult(
        signal_type=signal.type,
        confirmed=(confirmed == total and total > 0),
        levels_checked=checked,
        levels_confirmed=confirmed,
        confidence=confidence,
        steps=steps,
        notes=notes,
    )
