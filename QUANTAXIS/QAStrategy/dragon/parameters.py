"""Versioned dragon strategy parameters (JSON-overridable, hashable)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace as _replace
from hashlib import sha256
from pathlib import Path
from typing import Any, Optional

__all__ = ["DragonParameters"]

DEFAULT_PATH = Path(__file__).with_name("parameters_v1.json")


@dataclass(frozen=True)
class DragonParameters:
    version: str = "dragon_v1"
    min_history_bars: int = 5
    leader_lookback: int = 20
    top_lookback: int = 60
    wave_lookback: int = 120
    board_limit: int = 8
    max_candidates: int = 200
    max_scan_universe: int = 6000
    min_amount_ma20: float = 30_000_000.0
    exclude_st: bool = True
    exclude_bj: bool = True
    max_membership_age_days: int = 7
    first_limit_lookback: int = 20
    top_min_bars: int = 20
    regime_amount_days: int = 250
    second_wave_require_volume: bool = True
    second_wave_min_gain: float = 0.50
    second_wave_retrace_low: float = 0.382
    second_wave_retrace_high: float = 0.50
    top_risk_threshold: float = 0.50
    horizons: tuple[int, ...] = (1, 3, 5, 10, 20)
    min_condition_samples: int = 20
    initial_cash: float = 100_000.0
    fee_rate: float = 0.00025
    stamp_rate: float = 0.0005
    transfer_rate: float = 0.00001
    slippage: float = 0.0005
    max_holding_sessions: int = 20
    stop_loss_pct: float = 0.08

    def validate(self) -> None:
        if not self.version.strip():
            raise ValueError("version 不能为空")
        if self.min_history_bars < 2:
            raise ValueError("min_history_bars 必须 >= 2")
        for label in ("leader_lookback", "top_lookback", "wave_lookback",
                      "max_holding_sessions"):
            if int(getattr(self, label)) < 1:
                raise ValueError(f"{label} 必须为正整数")
        if int(self.max_membership_age_days) < 1:
            raise ValueError("max_membership_age_days 必须 >= 1")
        if int(self.first_limit_lookback) < 1:
            raise ValueError("first_limit_lookback 必须 >= 1")
        if int(self.top_min_bars) < 3:
            raise ValueError("top_min_bars 必须 >= 3")
        if int(self.regime_amount_days) < 20:
            raise ValueError("regime_amount_days 必须 >= 20")
        if not 0 < float(self.stop_loss_pct) < 1:
            raise ValueError("stop_loss_pct 必须在 (0, 1) 内")
        if not 1 <= int(self.board_limit) <= 30:
            raise ValueError("board_limit 必须在 1..30")
        if not 1 <= int(self.max_candidates) <= 2000:
            raise ValueError("max_candidates 必须在 1..2000")
        if not 1 <= int(self.max_scan_universe) <= 8000:
            raise ValueError("max_scan_universe 必须在 1..8000")
        if not 0 <= float(self.second_wave_retrace_low) < float(self.second_wave_retrace_high) <= 1:
            raise ValueError("第二春回撤区间必须满足 0 <= low < high <= 1")
        if tuple(self.horizons) != (1, 3, 5, 10, 20):
            raise ValueError("horizons 固定为 (1,3,5,10,20)，与四区块契约一致")
        if self.initial_cash <= 0:
            raise ValueError("initial_cash 必须为正数")
        for label in ("fee_rate", "stamp_rate", "transfer_rate", "slippage"):
            if not 0 <= float(getattr(self, label)) < 0.1:
                raise ValueError(f"{label} 超出合理范围")

    @classmethod
    def load(cls, path: Optional[str | Path] = None) -> "DragonParameters":
        target = Path(path) if path else DEFAULT_PATH
        if not target.is_file():
            params = cls()
        else:
            payload = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("参数文件必须是 JSON object")
            known = {field for field in cls.__dataclass_fields__}  # type: ignore[attr-defined]
            unknown = set(payload) - known
            if unknown:
                raise ValueError(f"未知参数: {sorted(unknown)}")
            if "horizons" in payload:
                payload["horizons"] = tuple(payload["horizons"])
            params = cls(**payload)
        params.validate()
        return params

    def replace(self, **changes: Any) -> "DragonParameters":
        params = _replace(self, **changes)
        params.validate()
        return params

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["horizons"] = list(self.horizons)
        return payload

    def params_hash(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)
        return sha256(payload.encode("utf-8")).hexdigest()[:16]
