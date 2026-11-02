"""Versioned engineering hypotheses, not numeric formulas attributed to the book."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from typing import Any, Mapping

from .contracts import InputUnavailable, require_text


@dataclass(frozen=True)
class VPAParameters:
    version: str
    normalization_window: int
    atr_window: int
    minimum_bars: int
    maximum_bars: int
    context_window: int
    pivot_left: int
    pivot_right: int
    zone_minimum_touches: int
    zone_tolerance_atr: float
    consolidation_minimum_bars: int
    consolidation_maximum_width_atr: float
    confirmation_bars: int
    event_lookback: int
    high_volume_ratio: float
    ultra_volume_ratio: float
    low_volume_ratio: float
    wide_spread_ratio: float
    narrow_body_ratio: float
    small_body_fraction: float
    doji_body_fraction: float
    directional_body_fraction: float
    long_wick_fraction: float
    doji_wick_fraction: float
    high_close_location: float
    low_close_location: float
    turnover_price_tolerance: float
    adjustment_relative_tolerance: float
    evaluation_horizons: tuple[int, ...]

    def __post_init__(self) -> None:
        require_text(self.version, "parameter version")
        integer_keys = (
            "normalization_window", "atr_window", "minimum_bars", "maximum_bars",
            "context_window", "pivot_left", "pivot_right", "zone_minimum_touches",
            "consolidation_minimum_bars", "confirmation_bars", "event_lookback",
        )
        for key in integer_keys:
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise InputUnavailable(f"parameters.{key}: positive integer required")
        for item in fields(self):
            if item.name in integer_keys or item.name in ("version", "evaluation_horizons"):
                continue
            value = getattr(self, item.name)
            if type(value) not in (float, int) or not isfinite(value) or value <= 0:
                raise InputUnavailable(f"parameters.{item.name}: finite positive number required")
        horizons = self.evaluation_horizons
        if (not isinstance(horizons, tuple) or not horizons
                or any(type(x) is not int or x < 1 for x in horizons)
                or tuple(sorted(set(horizons))) != horizons):
            raise InputUnavailable("parameters: ordered unique positive evaluation horizons required")
        if not 0 < self.low_volume_ratio < 1 < self.high_volume_ratio < self.ultra_volume_ratio:
            raise InputUnavailable("parameters: invalid volume threshold ordering")
        if not 0 < self.doji_body_fraction < self.small_body_fraction < self.directional_body_fraction <= 1:
            raise InputUnavailable("parameters: invalid body fraction ordering")
        if not 0 < self.low_close_location < 0.5 < self.high_close_location < 1:
            raise InputUnavailable("parameters: invalid close-location ordering")
        if (self.long_wick_fraction >= 1 or self.doji_wick_fraction >= 0.5
                or self.zone_tolerance_atr > 2 or self.turnover_price_tolerance >= 1
                or self.adjustment_relative_tolerance >= 0.01
                or self.wide_spread_ratio <= 1 or self.narrow_body_ratio >= 1):
            raise InputUnavailable("parameters: invalid shape or quality tolerance")
        required = max(self.normalization_window + 1, self.atr_window + 2,
                       self.context_window + self.pivot_left + self.pivot_right + 1)
        if (not required <= self.minimum_bars <= self.maximum_bars <= 2000
                or self.zone_minimum_touches < 2
                or self.consolidation_minimum_bars > self.context_window
                or self.event_lookback > self.context_window
                or self.confirmation_bars > self.context_window):
            raise InputUnavailable("parameters: inconsistent history or resource bounds")

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> VPAParameters:
        if not isinstance(payload, Mapping) or set(payload) != {item.name for item in fields(cls)}:
            raise InputUnavailable("parameters: complete explicit fields required; unknown fields rejected")
        values = dict(payload)
        if not isinstance(values["evaluation_horizons"], (list, tuple)):
            raise InputUnavailable("parameters: evaluation_horizons must be a sequence")
        values["evaluation_horizons"] = tuple(values["evaluation_horizons"])
        return cls(**values)

    @classmethod
    def load(cls, path: Path | None = None) -> VPAParameters:
        snapshot = path if path is not None else Path(__file__).with_name("parameters_v1.json")
        return cls.from_mapping(json.loads(snapshot.read_text(encoding="utf-8")))

    @property
    def snapshot(self) -> dict[str, Any]:
        result = asdict(self)
        result["evaluation_horizons"] = list(self.evaluation_horizons)
        return result

    @property
    def hash(self) -> str:
        payload = json.dumps(self.snapshot, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False)
        return sha256(payload.encode("utf-8")).hexdigest()
