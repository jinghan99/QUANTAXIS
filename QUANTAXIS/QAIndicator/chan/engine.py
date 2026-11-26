"""缠论分析引擎（全量 + 增量）。

对应 ``doc/chan/01-spec-v0.1.md`` §1 分层：本模块属于 L2 结构层，
只依赖参数与纯计算模块，不访问数据库、不发网络请求。

两层更新
--------
- **K 线层（真正增量）**：新 bar 只经过一次 ``remove_include``，
  命中包含时替换 ``NewBar``，否则追加；同 ``dt`` 视为时间延伸，
  替换最后一根原始 K 线后重建该层。
- **结构层（全量重建）**：分型 → 笔 → 线段 → 中枢 → 走势 → 信号
  基于 ``NewBar`` 序列重算。数据结构规模小，O(n) 重建代价可控，
  且保证“增量结果 == 全量重算结果”（C-4.6 / P1-15）。

真正的 O(1) 尾部结构更新留待后续版本；当前以正确性优先。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Sequence

from .bars import NewBar, RawBar, remove_include, to_new_bars, validate_bars
from .bi import BI, find_bis
from .force import macd
from .fx import FX, find_fxs
from .params import ChanParams
from .signals import Signal, confirm_by_breakout, find_signals, mark_conflicts
from .trend import Trend, classify_trends
from .xd import XD, build_xds
from .zs import ZS, build_zs_seq

__all__ = ["ChanResult", "ChanEngine", "analyze", "apply_signal_lifecycle"]


@dataclass
class ChanResult:
    """一次缠论分析的完整结果。"""

    symbol: str
    freq: str
    params: ChanParams
    params_hash: str
    bars_raw: List[RawBar]
    bars: List[NewBar]
    fxs: List[FX]
    bis: List[BI]
    xds: List[XD]
    zs_list: List[ZS]
    trends: List[Trend]
    signals: List[Signal]
    hist: List[float]
    #: MACD 黄白线（与 ``hist`` 同索引、同长度；仅供观测层使用，不参与判定）
    dif: List[float] = field(default_factory=list)
    dea: List[float] = field(default_factory=list)
    state: str = "available"
    notes: List[str] = field(default_factory=list)

    @property
    def last_dt(self) -> datetime | None:
        return self.bars_raw[-1].dt if self.bars_raw else None

    def to_dict(self) -> Dict[str, object]:
        return {
            "meta": {
                "symbol": self.symbol,
                "freq": self.freq,
                "params_hash": self.params_hash,
                "state": self.state,
                "bars": len(self.bars_raw),
                "new_bars": len(self.bars),
                "fx": len(self.fxs),
                "bi": len(self.bis),
                "xd": len(self.xds),
                "zs": len(self.zs_list),
                "signals": len(self.signals),
                "notes": self.notes,
            },
            "fxs": [
                {
                    "dt": f.dt.isoformat(sep=" "),
                    "mark": f.mark,
                    "price": round(f.fx, 4),
                    "strength": round(f.strength, 4),
                    "grade": f.grade,
                }
                for f in self.fxs
            ],
            "bis": [
                {
                    "sdt": b.sdt.isoformat(sep=" "),
                    "edt": b.edt.isoformat(sep=" "),
                    "direction": b.direction,
                    "start": round(b.start_price, 4),
                    "end": round(b.end_price, 4),
                    "high": round(b.high, 4),
                    "low": round(b.low, 4),
                    "power": round(b.power_price, 4),
                    "length": b.length,
                }
                for b in self.bis
            ],
            "xd": [x.to_dict() for x in self.xds],
            "zs": [z.to_dict() for z in self.zs_list],
            "trends": [t.to_dict() for t in self.trends],
            "signals": [s.to_dict() for s in self.signals],
        }

    def latest_signals(self, n: int = 1) -> List[Signal]:
        return self.signals[-n:] if n > 0 else []


def apply_signal_lifecycle(signals, bars, params=None):
    """按最后一根收盘更新信号生命周期（confirmed / invalidated / expired）。

    只改 ``status`` 与 ``lifecycle``，不增删信号、不改价格；失效或过期信号由
    展示层降级，避免旧的高分信号被当作“当前买点”。
    """
    params = params or ChanParams()
    if not bars:
        return list(signals)
    last_close = float(bars[-1].close)
    last_dt = bars[-1].dt
    bar_index = {bar.dt.date(): position for position, bar in enumerate(bars)}
    for signal in signals:
        if signal.dt_confirm is not None and signal.status == "pending":
            signal.status = "confirmed"
        invalid = (signal.direction > 0
                   and signal.price_invalidate > 0 and last_close < signal.price_invalidate)
        invalid = invalid or (signal.direction < 0
                              and signal.price_invalidate > 0 and last_close > signal.price_invalidate)
        if invalid:
            signal.status = "invalidated"
            signal.lifecycle.append({
                "state": "invalidated", "dt": last_dt.isoformat(sep=" "),
                "reason": "close_beyond_invalidate",
            })
            continue
        if (params.signal_ttl_bars > 0 and signal.status == "confirmed"
                and signal.dt_confirm is not None):
            position = bar_index.get(signal.dt_confirm.date())
            if position is not None and len(bars) - 1 - position > params.signal_ttl_bars:
                signal.status = "expired"
                signal.lifecycle.append({
                    "state": "expired", "dt": last_dt.isoformat(sep=" "),
                    "reason": "beyond_signal_ttl",
                })
    return list(signals)


class ChanEngine:
    """缠论分析器，支持全量分析与逐 bar 增量分析。"""

    def __init__(self, params: ChanParams | None = None) -> None:
        self.params = params or ChanParams()
        self.params.validate()
        self._bars_raw: List[RawBar] = []
        self._bars: List[NewBar] = []
        self.result: ChanResult | None = None

    # ------------------------------------------------------------------
    # 全量分析
    # ------------------------------------------------------------------
    def analyze(
        self,
        raw_bars: Sequence[RawBar],
        symbol: str | None = None,
        freq: str | None = None,
    ) -> ChanResult:
        if not raw_bars:
            raise ValueError("raw_bars 不能为空")

        bars_in = list(raw_bars)
        for i, bar in enumerate(bars_in):
            if bar.idx < 0:
                bar.idx = i
        validate_bars(bars_in)

        self._bars_raw = bars_in
        self._bars = to_new_bars(bars_in)
        self.result = self._build(symbol, freq)
        return self.result

    # ------------------------------------------------------------------
    # 增量分析
    # ------------------------------------------------------------------
    @property
    def bars_raw(self) -> List[RawBar]:
        return list(self._bars_raw)

    @property
    def bars(self) -> List[NewBar]:
        return list(self._bars)

    def reset(self) -> None:
        self._bars_raw = []
        self._bars = []
        self.result = None

    def update_bar(self, bar: RawBar) -> ChanResult:
        """增量喂入一根 K 线并返回最新分析结果。

        - 同 ``dt``：视为时间延伸，替换最后一根后重建 K 线层；
        - 更早 ``dt``：拒绝（保持时序不可逆，C-1.2）；
        - 新 ``dt``：只对这根 bar 做一次包含处理。
        """
        validate_bars([bar])

        if self._bars_raw and bar.dt == self._bars_raw[-1].dt:
            bar.idx = len(self._bars_raw) - 1
            self._bars_raw[-1] = bar
            self._bars = to_new_bars(self._bars_raw)
        elif self._bars_raw and bar.dt < self._bars_raw[-1].dt:
            raise ValueError(
                f"K 线时间必须递增：{bar.dt} < {self._bars_raw[-1].dt}"
            )
        else:
            bar.idx = len(self._bars_raw)
            self._bars_raw.append(bar)
            self._append_new_bar(bar)

        self.result = self._build(None, None)
        return self.result

    def replay(self, raw_bars: Sequence[RawBar]) -> List[ChanResult]:
        """逐 bar 回放，返回每个时点的快照。"""
        self.reset()
        snaps: List[ChanResult] = []
        for bar in raw_bars:
            snaps.append(self.update_bar(bar))
        return snaps

    # ------------------------------------------------------------------
    def _append_new_bar(self, bar: RawBar) -> None:
        if len(self._bars) < 2:
            direction = self._bars[-1].direction if self._bars else 0
            self._bars.append(NewBar.from_raw(bar, direction))
            return
        merged, nb = remove_include(
            self._bars[-2], self._bars[-1], bar, last_dir=self._bars[-1].direction
        )
        if merged:
            self._bars[-1] = nb
        else:
            self._bars.append(nb)

    # ------------------------------------------------------------------
    def _build(self, symbol: str | None, freq: str | None) -> ChanResult:
        if not self._bars_raw:
            raise ValueError("bars_raw 不能为空")

        symbol = symbol or self._bars_raw[0].symbol
        freq = freq or self._bars_raw[0].freq

        fxs = find_fxs(self._bars, self.params)
        bis = find_bis(self._bars, fxs, self.params)
        xds = build_xds(bis, self.params)

        notes: List[str] = []
        degraded = False
        if self.params.zs_basis == "bi":
            # 显式选择笔中枢（对照口径），不算降级
            segments = list(bis)
            basis = "bi"
            notes.append("zs_basis=bi（显式配置）")
        elif xds:
            segments: List[object] = list(xds)
            basis = "xd"
        else:
            segments = list(bis)
            basis = "bi"
            degraded = True
            notes.append("xd_unavailable: zs_basis 降级为 bi（C-6.1）")

        zs_list = build_zs_seq(segments, self.params, basis=basis)
        trends = classify_trends(zs_list)

        closes = [b.close for b in self._bars]
        dif, dea, hist = macd(
            closes,
            self.params.macd_fast,
            self.params.macd_slow,
            self.params.macd_signal,
        )
        signals = find_signals(
            segments,
            zs_list,
            hist,
            self.params,
            symbol=symbol,
            freq=freq,
            dif=dif,
            dea=dea,
            bars=self._bars_raw,
        )
        if self.params.confirm_mode == "breakout":
            confirm_by_breakout(signals, self._bars_raw)
        mark_conflicts(signals, self._bars_raw, window=5)
        apply_signal_lifecycle(signals, self._bars_raw, self.params)

        return ChanResult(
            symbol=symbol,
            freq=freq,
            params=self.params,
            params_hash=self.params.params_hash(),
            bars_raw=list(self._bars_raw),
            bars=list(self._bars),
            fxs=fxs,
            bis=bis,
            xds=xds,
            zs_list=zs_list,
            trends=trends,
            signals=signals,
            hist=hist,
            dif=dif,
            dea=dea,
            state="degraded" if degraded else "available",
            notes=notes,
        )


def analyze(
    raw_bars: Sequence[RawBar],
    params: ChanParams | None = None,
    symbol: str | None = None,
    freq: str | None = None,
) -> ChanResult:
    """便捷函数（一次性全量分析）。"""
    return ChanEngine(params).analyze(raw_bars, symbol=symbol, freq=freq)
