"""Dragon strategy contracts: status enums, request validation and errors."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from QUANTAXIS.QAData.dragon.bars import normalize_security_id

__all__ = [
    "STATUSES",
    "STATUS_LABELS",
    "STAGES",
    "STRATEGY_ID",
    "DragonConflict",
    "DragonInputError",
    "DragonUnavailable",
    "ScanRequest",
]

STRATEGY_ID = "dragon"
STATUSES = ("queued", "running", "completed", "partial", "failed", "cancelled")
STATUS_LABELS = {
    "queued": "排队中",
    "running": "运行中",
    "completed": "已完成",
    "partial": "部分可用",
    "failed": "失败",
    "cancelled": "已取消",
}
STAGES = ("candidate", "leader", "top_risk", "second_wave_watch", "second_wave_triggered")


class DragonUnavailable(RuntimeError):
    status = "unavailable"


class DragonInputError(ValueError):
    status = "unavailable"


class DragonConflict(RuntimeError):
    status = "conflict"


@dataclass(frozen=True)
class ScanRequest:
    scope: str = "all"
    securities: tuple[str, ...] = ()
    as_of: Optional[str] = None
    board_limit: int = 8
    max_candidates: int = 200

    def __post_init__(self) -> None:
        if self.scope not in ("all", "specified"):
            raise DragonInputError("scope 必须为 all 或 specified")
        if self.scope == "specified" and not self.securities:
            raise DragonInputError("scope=specified 时必须提供 securities")
        if self.scope == "all" and self.securities:
            raise DragonInputError("scope=all 时不得传入 securities")
        if not 1 <= int(self.board_limit) <= 30:
            raise DragonInputError("board_limit 必须在 1..30")
        if not 1 <= int(self.max_candidates) <= 2000:
            raise DragonInputError("max_candidates 必须在 1..2000")
        if self.as_of is not None:
            try:
                parsed = date.fromisoformat(self.as_of)
            except ValueError as exc:
                raise DragonInputError("as_of 必须为 YYYY-MM-DD") from exc
            if parsed > date.today():
                raise DragonInputError("as_of 不得晚于今天")
        normalized = tuple(dict.fromkeys(normalize_security_id(item) for item in self.securities))
        object.__setattr__(self, "securities", normalized)
