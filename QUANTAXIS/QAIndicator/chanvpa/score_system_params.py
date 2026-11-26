"""三评分体系参数（Chan / Supply / Demand / Trend）与稳定哈希。

冻结口径见 ``doc/chanvpa/04-score-system-v2.md``。数值均为研究假设，
改动必须提升 ``version`` 并重新登记试验。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from typing import Any, Mapping

__all__ = ["DEFAULT_PATH", "ScoreSystemParams"]

DEFAULT_PATH = Path(__file__).with_name("score_system_v2.json")

_WEIGHT_GROUPS = {
    "chan": ("chan_structure", "chan_bi_zs", "chan_divergence", "chan_buy_type", "chan_risk"),
    "supply": ("supply_volume", "supply_range", "supply_efficiency", "supply_support"),
    "demand": ("demand_volume", "demand_price", "demand_close", "demand_breakout"),
    "trend": ("trend_ma", "trend_slope", "trend_momentum", "trend_swing"),
}


@dataclass(frozen=True)
class ScoreSystemParams:
    version: str
    minimum_completeness: float
    top_chan: float
    top_vpa: float
    top_trend: float
    vpa_supply: float
    vpa_demand: float
    chan_structure: float
    chan_bi_zs: float
    chan_divergence: float
    chan_buy_type: float
    chan_risk: float
    supply_volume: float
    supply_range: float
    supply_efficiency: float
    supply_support: float
    demand_volume: float
    demand_price: float
    demand_close: float
    demand_breakout: float
    trend_ma: float
    trend_slope: float
    trend_momentum: float
    trend_swing: float
    gate_watch_chan: float
    gate_watch_supply: float
    gate_focus_chan: float
    gate_focus_vpa: float
    gate_supply_min: float
    gate_demand_min: float
    gate_demand_confirm: float
    gate_candidate_chan: float
    gate_trend_chan: float
    gate_trend_vpa: float
    gate_trend_score: float
    buy_lookback_bars: int
    support_lookback_bars: int
    leg_length_ratio: float

    def validate(self) -> None:
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("version 必须为非空文本")
        for name in ("minimum_completeness", "top_chan", "top_vpa", "top_trend",
                     "vpa_supply", "vpa_demand"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError(f"{name} 必须为非负有限数")
        if abs(self.top_chan + self.top_vpa + self.top_trend - 1.0) > 1e-6:
            raise ValueError("一级权重之和必须为 1")
        if abs(self.vpa_supply + self.vpa_demand - 1.0) > 1e-6:
            raise ValueError("VPA 子模块权重之和必须为 1")
        if not 0 < self.minimum_completeness <= 1:
            raise ValueError("minimum_completeness 需在 (0, 1]")
        for group, names in _WEIGHT_GROUPS.items():
            total = sum(getattr(self, name) for name in names)
            if abs(total - 100.0) > 1e-6:
                raise ValueError(f"{group} 子项权重之和必须为 100，实际 {total}")
            if any(getattr(self, name) <= 0 for name in names):
                raise ValueError(f"{group} 子项权重必须为正")
        for name in ("gate_watch_chan", "gate_watch_supply", "gate_focus_chan",
                     "gate_focus_vpa", "gate_supply_min", "gate_demand_min",
                     "gate_demand_confirm", "gate_candidate_chan", "gate_trend_chan",
                     "gate_trend_vpa", "gate_trend_score"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not 0 <= value <= 100:
                raise ValueError(f"{name} 需在 0..100")
        if not (self.gate_watch_chan <= self.gate_focus_chan <= self.gate_candidate_chan
                <= 100):
            raise ValueError("Chan 门控阈值顺序非法")
        if not (self.gate_demand_min <= self.gate_demand_confirm <= 100):
            raise ValueError("需求门控阈值顺序非法")
        if type(self.buy_lookback_bars) is not int or self.buy_lookback_bars < 1:
            raise ValueError("buy_lookback_bars 必须为正整数")
        if type(self.support_lookback_bars) is not int or self.support_lookback_bars < 10:
            raise ValueError("support_lookback_bars 必须 >= 10")
        if not 0 < self.leg_length_ratio < 1:
            raise ValueError("leg_length_ratio 需在 (0, 1)")

    # ------------------------------------------------------------------
    @property
    def snapshot(self) -> dict[str, Any]:
        return asdict(self)

    def canonical_json(self) -> str:
        payload = {key: (round(value, 6) if isinstance(value, float) else value)
                   for key, value in self.snapshot.items()}
        return json.dumps(payload, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)

    def params_hash(self) -> str:
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()[:16]

    @property
    def hash(self) -> str:
        return self.params_hash()

    # ------------------------------------------------------------------
    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> "ScoreSystemParams":
        expected = {item.name for item in fields(cls)}
        actual = set(payload)
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        if missing:
            raise ValueError(f"参数缺字段：{missing}")
        if unknown:
            raise ValueError(f"参数含未知字段：{unknown}")
        params = cls(**dict(payload))
        params.validate()
        return params

    @classmethod
    def load(cls, path: Path | None = None) -> "ScoreSystemParams":
        snapshot = path if path is not None else DEFAULT_PATH
        return cls.from_mapping(json.loads(Path(snapshot).read_text(encoding="utf-8")))
