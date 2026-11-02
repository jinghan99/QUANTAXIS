"""Explicit, research-only VPA inputs; importing this module performs no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
import re
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

SHANGHAI = ZoneInfo("Asia/Shanghai")
BAR_COLUMNS = ("date", "security_id", "open", "high", "low", "close", "volume", "amount")


class Clock(Protocol):
    as_of_date: date
    decision_time: datetime


class InputUnavailable(ValueError):
    """Evidence cannot support the requested analysis; never substitute data."""
    status = "unavailable"


def require_text(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise InputUnavailable(f"{label}: nonempty text required")


def aware(value: Any, label: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise InputUnavailable(f"{label}: timezone-aware datetime required")


def validate_identity(value: Any) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"(SH|SZ|BJ):[0-9]{6}", value):
        raise InputUnavailable("security_id: explicit SH/SZ/BJ market required")
    market, code = value.split(":")
    prefixes = {"SH": ("600", "601", "603", "605", "688", "689"),
                "SZ": ("000", "001", "002", "003", "300", "301"), "BJ": ("920",)}
    if not code.startswith(prefixes[market]):
        raise InputUnavailable("security_id: unsupported A-share identity")


@dataclass(frozen=True)
class Evidence:
    source: str
    data_version: str
    observed_through: date
    available_at: datetime

    def validate(self, context: Clock, label: str) -> None:
        require_text(self.source, f"{label}.source")
        require_text(self.data_version, f"{label}.data_version")
        aware(self.available_at, f"{label}.available_at")
        if type(self.observed_through) is not date or self.observed_through != context.as_of_date:
            raise InputUnavailable(f"{label}: explicit coverage through as_of_date required")
        if self.available_at > context.decision_time:
            raise InputUnavailable(f"{label}: not available at decision_time")


@dataclass(frozen=True)
class Adjustment:
    method: str
    anchor: date
    raw_version: str
    actions_version: str


@dataclass(frozen=True)
class StockInput:
    security_id: str
    raw_bars: pd.DataFrame
    qfq_bars: pd.DataFrame
    raw_evidence: Evidence
    qfq_evidence: Evidence
    actions_evidence: Evidence
    adjustment: Adjustment
    volume_unit: str
    amount_unit: str
    price_unit: str
    bars_complete: bool
    calendar_coverage_verified: bool
    volume_comparable: bool
    suspended: bool
