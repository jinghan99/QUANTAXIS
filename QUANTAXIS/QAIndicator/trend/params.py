"""Versioned trend profile parameters (indicator layer).

The dataclass lives here so ``QAIndicator.trend.factors`` depends only on the
indicator package; ``QAStrategy.trend.params`` re-exports it together with the
board presets.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

__all__ = ["TrendProfile"]

@dataclass(frozen=True)
class TrendProfile:
    """One ranking profile (mid-term or short-term launch)."""

    board_kind: str
    label: str
    window: int
    min_valid: int
    min_bars: int
    ma_periods: tuple[int, ...]
    suspension_window: int
    suspension_limit: int
    one_word_window: int
    one_word_limit: int
    liquidity_window: int = 20
    liquidity_min_amount: float = 30_000_000.0
    liquidity_min_obs: int = 15
    listing_min_days: int = 120
    winsor_low: float = 0.01
    winsor_high: float = 0.99
    weight_f1: float = 0.45
    weight_f2: float = 0.30
    weight_f3: float = 0.25
    ema_alpha: float = 0.5
    entry_score: float = 75.0
    exit_score: float = 65.0
    strong_r2: float = 0.6
    er_high: float = 0.35
    params_version: str = "trend_v1"

    def __post_init__(self) -> None:
        if self.board_kind not in ("long_60", "launch_20"):
            raise ValueError("board_kind must be long_60 or launch_20")
        if self.window < 2 or self.min_valid < 2 or self.min_valid > self.window:
            raise ValueError("window/min_valid are invalid")
        if self.min_bars < self.window + 1:
            raise ValueError("min_bars must cover factor2")
        if self.suspension_limit < 0 or self.one_word_limit < 0:
            raise ValueError("filter limits must be non-negative")
        if not 0 <= self.winsor_low < self.winsor_high <= 1:
            raise ValueError("winsor bounds are invalid")
        if abs(self.weight_f1 + self.weight_f2 + self.weight_f3 - 1.0) > 1e-9:
            raise ValueError("factor weights must sum to 1")
        if not 0 < self.ema_alpha <= 1:
            raise ValueError("ema_alpha must be in (0, 1]")

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["ma_periods"] = list(self.ma_periods)
        return payload

    @property
    def params_hash(self) -> str:
        encoded = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


