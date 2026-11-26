"""Research-only funnel inputs. No fetching, persistence or account operations."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo
import re

import numpy as np
import pandas as pd

SHANGHAI = ZoneInfo("Asia/Shanghai")


class GateMode(str, Enum):
    SOFT = "soft"
    HARD = "hard"
    MIXED = "mixed"


class FunnelSignal(str, Enum):
    BUY = "buy"
    WATCH = "watch"
    SKIP = "skip"


class InputUnavailable(ValueError):
    """Missing, stale, inconsistent or not-yet-known business evidence."""


class InputCancelled(RuntimeError):
    """The operator cancelled the run before it produced research results."""


def number(value: Any, label: str, minimum: float | None = None,
           maximum: float | None = None) -> float:
    if isinstance(value, (bool, str)) or not isinstance(value, (int, float, np.number)):
        raise InputUnavailable(f"{label}: expected finite number")
    result = float(value)
    if not isfinite(result) or minimum is not None and result < minimum or maximum is not None and result > maximum:
        raise InputUnavailable(f"{label}: out of range or nonfinite")
    return result


def identity(value: str) -> tuple[str, str]:
    if not isinstance(value, str) or not re.fullmatch(r"(SH|SZ|BJ):[0-9]{6}", value):
        raise InputUnavailable(f"security_id: explicit market required: {value!r}")
    market, code = value.split(":")
    prefixes = {"SH": ("600", "601", "603", "605", "688", "689"),
                "SZ": ("000", "001", "002", "003", "300", "301"), "BJ": ("920",)}
    if not code.startswith(prefixes[market]):
        raise InputUnavailable(f"unsupported stock identity: {value}")
    return market, code


@dataclass(frozen=True)
class RunContext:
    run_id: str
    as_of_date: date
    decision_time: datetime
    trading_dates: tuple[date, ...]
    universe_version: str
    budget_yuan: Decimal
    environment: str = "dev"
    strategy_id: str = "funnel"

    def validate(self) -> None:
        if self.environment != "dev" or self.strategy_id != "funnel":
            raise InputUnavailable("this package supports dev research runs only")
        if not self.run_id.strip() or not self.universe_version.strip():
            raise InputUnavailable("run_id and PIT universe_version are required")
        if not isinstance(self.budget_yuan, Decimal) or not self.budget_yuan.is_finite() or self.budget_yuan <= 0:
            raise InputUnavailable("explicit positive Decimal research budget required")
        if type(self.as_of_date) is not date:
            raise InputUnavailable("as_of_date must be a date")
        if not isinstance(self.decision_time, datetime) or self.decision_time.utcoffset() is None:
            raise InputUnavailable("decision_time requires timezone")
        close_time = datetime.combine(self.as_of_date, time(15), SHANGHAI)
        if self.decision_time < close_time:
            raise InputUnavailable("incomplete daily bar: decision precedes market close")
        if (not self.trading_dates or any(type(d) is not date for d in self.trading_dates)
                or tuple(sorted(set(self.trading_dates))) != self.trading_dates
                or self.trading_dates[-1] != self.as_of_date):
            raise InputUnavailable("explicit ordered trading_dates must end at as_of_date")


@dataclass(frozen=True)
class Evidence:
    source: str
    version: str
    observed_date: date
    available_at: datetime

    def validate(self, context: RunContext, label: str, current: bool = True) -> None:
        if not self.source.strip() or not self.version.strip():
            raise InputUnavailable(f"{label}: source and version required")
        if type(self.observed_date) is not date:
            raise InputUnavailable(f"{label}: invalid observation date")
        if not isinstance(self.available_at, datetime) or self.available_at.utcoffset() is None:
            raise InputUnavailable(f"{label}: available_at requires timezone")
        if self.observed_date > context.as_of_date or self.available_at > context.decision_time:
            raise InputUnavailable(f"{label}: future evidence")
        if self.available_at.astimezone(SHANGHAI).date() < self.observed_date:
            raise InputUnavailable(f"{label}: available before observation")
        if current and self.observed_date != context.as_of_date:
            raise InputUnavailable(f"{label}: stale observation")


@dataclass(frozen=True)
class MarketInput:
    phase: str
    fear_greed_index: float
    index_close: float
    index_ma20: float
    allowed_sectors: tuple[str, ...]
    sector_gate_active: bool
    sector_coverage: float
    sector_sample_count: int
    evidence: Evidence


@dataclass(frozen=True)
class SectorInput:
    stock_flow_score: float
    net_inflow_yi: float
    volume_ratio: float
    board_flow_score: float
    board_net_inflow_yi: float
    board_net_ratio_pct: float
    evidence: Evidence
    membership_evidence: Evidence


@dataclass(frozen=True)
class FundamentalInput:
    pe: float
    pb: float
    pe_quality: str
    pb_quality: str
    revenue_growth_pct: float
    profit_growth_pct: float
    roe_pct: float
    debt_ratio_pct: float
    northbound_ratio_pct: float
    dividend_yield_pct: float
    turnover_ratio_pct: float
    float_market_value_yi: float
    report_period: date
    evidence: Evidence


@dataclass(frozen=True)
class ProbabilityInput:
    raw_probability: float
    calibrated_probability: float
    model_version: str
    calibration_version: str
    parameter_hash: str
    training_end_date: date
    evidence: Evidence


@dataclass(frozen=True)
class SpecialOverlay:
    """None means unavailable; applicable=False is an evidenced non-applicability."""
    applicable: bool
    evidence: Evidence
    score: float | None = None
    weight: float | None = None
    buy_ready: bool = False
    sell: bool = False


@dataclass(frozen=True)
class StockInput:
    security_id: str
    name: str
    sector: str
    raw_close: float
    raw_previous_close: float
    amount_yuan: float
    minimum_lot: int
    volume_unit: str
    amount_unit: str
    raw_high_limit: float
    raw_low_limit: float
    is_st: bool
    suspended: bool
    listed_date: date
    raw_evidence: Evidence
    qfq_bars: pd.DataFrame
    qfq_evidence: Evidence
    adjustment_anchor: date
    adjustment_method: str
    sector_input: SectorInput | None
    fundamental: FundamentalInput | None
    probability: ProbabilityInput | None
    overlay: SpecialOverlay | None
    crowding_tags: tuple[str, ...] = ()
    # Industry board (CSRC/Sina) and its explicit cycle mapping.  The flow
    # ``sector`` above may be a concept board and must not drive macro scoring.
    industry: str | None = None
    cycle_sector: str | None = None

    def validate_bars(self, context: RunContext, max_close_ratio: float) -> pd.DataFrame:
        self.qfq_evidence.validate(context, "qfq")
        if self.volume_unit != "shares" or self.amount_unit != "yuan":
            raise InputUnavailable("explicit units required: volume=shares, amount=yuan")
        if self.adjustment_anchor != context.as_of_date or not self.adjustment_method.strip():
            raise InputUnavailable("qfq: explicit as-of anchor and calculation method required")
        frame = self.qfq_bars
        required = {"date", "security_id", "open", "high", "low", "close", "volume", "amount"}
        if not isinstance(frame, pd.DataFrame) or not required.issubset(frame.columns):
            raise InputUnavailable("qfq: required columns missing")
        if len(frame) < 200:
            raise InputUnavailable("qfq: 200 completed bars required for MA200")
        if not frame["security_id"].eq(self.security_id).all():
            raise InputUnavailable("qfq: security identity mismatch")
        days = tuple(frame["date"])
        if (any(type(d) is not date for d in days) or tuple(sorted(set(days))) != days
                or days[-1] != context.as_of_date or days[0] < self.listed_date):
            raise InputUnavailable("qfq: invalid date order, identity period or future/stale bars")
        expected = tuple(d for d in context.trading_dates if d >= days[0])
        if days != expected:
            raise InputUnavailable("qfq: trading calendar coverage gap")
        cols = ["open", "high", "low", "close", "volume", "amount"]
        if any(not pd.api.types.is_numeric_dtype(frame[c]) or pd.api.types.is_bool_dtype(frame[c]) for c in cols):
            raise InputUnavailable("qfq: numeric columns required")
        matrix = frame[cols].to_numpy(dtype=float)
        if not np.isfinite(matrix).all() or (matrix[:, :4] <= 0).any() or (matrix[:, 4:] < 0).any():
            raise InputUnavailable("qfq: nonfinite or invalid OHLC/volume/amount")
        if ((frame.high < frame[["open", "close", "low"]].max(axis=1)).any()
                or (frame.low > frame[["open", "close", "high"]].min(axis=1)).any()):
            raise InputUnavailable("qfq: illegal OHLC")
        ratios = frame.close.iloc[1:].to_numpy() / frame.close.iloc[:-1].to_numpy()
        if np.maximum(ratios, 1 / ratios).max() > max_close_ratio:
            raise InputUnavailable("qfq: adjacent close quality quarantine")
        if frame.volume.tail(20).sum() <= 0:
            raise InputUnavailable("qfq: volume evidence unavailable")
        if not np.isclose(float(frame.amount.iloc[-1]), self.amount_yuan, rtol=1e-6, atol=0.01):
            raise InputUnavailable("qfq/raw amount unit mismatch: expected yuan")
        return frame.copy(deep=True).set_index("date")


@dataclass
class CandidateResult:
    security_id: str
    name: str
    sector: str
    status: str
    signal: str = "skip"
    reasons: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    profile_type: str | None = None
    capacity_pass: bool = False
    production_eligible: bool = False


@dataclass
class ScanResult:
    status: str
    run_id: str
    strategy_id: str
    environment: str
    as_of_date: str
    decision_time: str
    universe_version: str
    parameter_version: str
    parameter_hash: str
    source_commit: str
    candidates: list[CandidateResult]
    errors: list[str] = field(default_factory=list)
    mode: str = "research"
    production_eligible: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-compatible results; callers decide whether to persist."""
        def primitive(value: Any) -> Any:
            if isinstance(value, np.generic):
                return primitive(value.item())
            if isinstance(value, float) and not isfinite(value):
                raise InputUnavailable("result contains nonfinite numeric value")
            if isinstance(value, dict):
                return {key: primitive(item) for key, item in value.items()}
            if isinstance(value, (list, tuple)):
                return [primitive(item) for item in value]
            return value

        return primitive(asdict(self))
