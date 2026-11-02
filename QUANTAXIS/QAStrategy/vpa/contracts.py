"""Strategy context/results and compatibility exports of QAData-owned inputs."""
from __future__ import annotations
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from math import isfinite
from typing import Any
import numpy as np
from .components import component

_data = component("QAData", "contracts")
Adjustment = _data.Adjustment
BAR_COLUMNS = _data.BAR_COLUMNS
Evidence = _data.Evidence
InputUnavailable = _data.InputUnavailable
SHANGHAI = _data.SHANGHAI
StockInput = _data.StockInput
aware = _data.aware
require_text = _data.require_text
validate_identity = _data.validate_identity


@dataclass(frozen=True)
class RunContext:
    run_id: str
    environment: str
    strategy_id: str
    code_version: str
    as_of_date: date
    decision_time: datetime
    trading_dates: tuple[date, ...]
    calendar_evidence: Evidence

    def validate(self) -> None:
        for key in ("run_id", "code_version"):
            require_text(getattr(self, key), key)
        if self.environment != "dev" or self.strategy_id != "vpa":
            raise InputUnavailable("only dev/vpa research analysis is supported")
        if type(self.as_of_date) is not date:
            raise InputUnavailable("as_of_date: date required")
        aware(self.decision_time, "decision_time")
        if self.decision_time < datetime.combine(self.as_of_date, time(15), SHANGHAI):
            raise InputUnavailable("daily bar is not complete at decision_time")
        days = self.trading_dates
        if (not isinstance(days, tuple) or not days
                or any(type(day) is not date for day in days)
                or tuple(sorted(set(days))) != days or days[-1] != self.as_of_date):
            raise InputUnavailable("trading_dates: ordered unique sessions ending at as_of_date required")
        if not isinstance(self.calendar_evidence, Evidence):
            raise InputUnavailable("calendar: explicit version and availability evidence required")
        self.calendar_evidence.validate(self, "calendar")


@dataclass
class VPAEvent:
    event_id: str
    kind: str
    direction: str
    observed_on: date
    status: str
    reference: str
    evidence: dict[str, Any]
    confirm_above: float | None = None
    confirm_below: float | None = None
    invalidate_below: float | None = None
    invalidate_above: float | None = None
    confirmed_on: date | None = None
    transitions: list[dict[str, str]] = field(default_factory=list)


def json_value(value: Any) -> Any:
    """Strict serialization: missing is null, and nonfinite results are errors."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return json_value(value.item())
    if isinstance(value, float) and not isfinite(value):
        raise InputUnavailable("result contains a nonfinite number")
    if isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    return value


@dataclass
class AnalysisResult:
    status: str
    run_id: str | None
    security_id: str | None
    as_of_date: date | None
    parameter_version: str
    parameter_hash: str
    metadata: dict[str, Any] = field(default_factory=dict)
    features: dict[str, Any] = field(default_factory=dict)
    structure: dict[str, Any] = field(default_factory=dict)
    events: list[VPAEvent] = field(default_factory=list)
    outlook: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    mode: str = "research"
    production_eligible: bool = False
    executable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return json_value(asdict(self))
