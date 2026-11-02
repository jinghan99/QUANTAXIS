"""Validate declared RAW/QFQ evidence and compute strictly trailing features."""
from __future__ import annotations

from datetime import date, datetime, time

import numpy as np
import pandas as pd

from .contracts import (
    Adjustment, BAR_COLUMNS, Evidence, InputUnavailable, SHANGHAI,
    StockInput, validate_identity,
)
from typing import Protocol


class ValidationContext(Protocol):
    as_of_date: date
    decision_time: datetime
    trading_dates: tuple[date, ...]

    def validate(self) -> None: ...


class NormalizationParameters(Protocol):
    minimum_bars: int
    maximum_bars: int
    adjustment_relative_tolerance: float
    turnover_price_tolerance: float


def _window(frame: pd.DataFrame, context: ValidationContext, security_id: str,
            parameters: NormalizationParameters, label: str) -> pd.DataFrame:
    if (not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique
            or not set(BAR_COLUMNS).issubset(frame.columns)):
        raise InputUnavailable(f"{label}: unique columns including {BAR_COLUMNS} required")
    if any(type(day) is not date for day in frame["date"]):
        raise InputUnavailable(f"{label}: dates must be datetime.date, not timestamps or strings")
    # Future rows do not enter history validation, baselines, pivots or outputs.
    selected = frame.loc[frame["date"] <= context.as_of_date].copy(deep=True).reset_index(drop=True)
    # Infer actual Python numeric objects after slicing. Future strings must not
    # force valid past values into an object dtype and change an old decision.
    selected = selected.infer_objects()
    if not parameters.minimum_bars <= len(selected) <= parameters.maximum_bars:
        raise InputUnavailable(f"{label}: require {parameters.minimum_bars}..{parameters.maximum_bars} completed bars")
    days = tuple(selected["date"])
    if tuple(sorted(set(days))) != days or days[-1] != context.as_of_date:
        raise InputUnavailable(f"{label}: duplicate, unordered, stale or missing dates")
    expected = tuple(day for day in context.trading_dates if day >= days[0])
    if days != expected:
        raise InputUnavailable(f"{label}: verified trading-calendar coverage gap")
    if not selected["security_id"].eq(security_id).all():
        raise InputUnavailable(f"{label}: market/security identity mismatch")
    columns = ["open", "high", "low", "close", "volume", "amount"]
    for column in columns:
        dtype = selected[column].dtype
        if (not pd.api.types.is_numeric_dtype(dtype) or pd.api.types.is_bool_dtype(dtype)
                or pd.api.types.is_complex_dtype(dtype)):
            raise InputUnavailable(f"{label}.{column}: real numeric values required")
    matrix = selected[columns].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(matrix).all() or (matrix <= 0).any():
        raise InputUnavailable(f"{label}: nonfinite/nonpositive OHLC, volume or amount; do not infer suspension")
    if ((selected["high"] < selected[["open", "low", "close"]].max(axis=1)).any()
            or (selected["low"] > selected[["open", "high", "close"]].min(axis=1)).any()):
        raise InputUnavailable(f"{label}: illegal OHLC")
    return selected.astype({column: float for column in columns})


def prepare_bars(context: ValidationContext, stock: StockInput,
                 parameters: NormalizationParameters) -> pd.DataFrame:
    """Return a detached QFQ frame, with original traded volume normalized to shares.

    The caller must supply trustworthy calendar and source/availability evidence.
    Merely possessing a recent reconstruction is not historical PIT validation.
    """
    context.validate()
    validate_identity(stock.security_id)
    for label in ("bars_complete", "calendar_coverage_verified", "volume_comparable"):
        if getattr(stock, label) is not True:
            raise InputUnavailable(f"{label}: explicit verified evidence required")
    if type(stock.suspended) is not bool or stock.suspended:
        raise InputUnavailable("suspended: explicit non-suspended input required")
    if stock.volume_unit not in ("shares", "100-share lots"):
        raise InputUnavailable("volume_unit: shares or 100-share lots required")
    if stock.price_unit != "CNY" or stock.amount_unit != "CNY":
        raise InputUnavailable("price and amount must explicitly use CNY")
    close_time = datetime.combine(context.as_of_date, time(15), SHANGHAI)
    for label in ("raw_evidence", "qfq_evidence", "actions_evidence"):
        evidence = getattr(stock, label)
        if not isinstance(evidence, Evidence):
            raise InputUnavailable(f"{label}: explicit source/version/availability required")
        evidence.validate(context, label)
        if label != "actions_evidence" and evidence.available_at < close_time:
            raise InputUnavailable(f"{label}: completed closing bar was not yet available")
    if len({stock.raw_evidence.source, stock.qfq_evidence.source, stock.actions_evidence.source}) != 1:
        raise InputUnavailable("mixed market-data/action sources are unsupported")
    adjustment = stock.adjustment
    if (not isinstance(adjustment, Adjustment) or not isinstance(adjustment.method, str)
            or not adjustment.method.strip() or type(adjustment.anchor) is not date
            or adjustment.anchor != context.as_of_date
            or adjustment.raw_version != stock.raw_evidence.data_version
            or adjustment.actions_version != stock.actions_evidence.data_version):
        raise InputUnavailable("QFQ: explicit as-of anchor, algorithm and matching RAW/actions versions required")
    raw = _window(stock.raw_bars, context, stock.security_id, parameters, "raw")
    adjusted = _window(stock.qfq_bars, context, stock.security_id, parameters, "qfq")
    if tuple(raw["date"]) != tuple(adjusted["date"]):
        raise InputUnavailable("RAW/QFQ dates differ")
    if "adj" not in adjusted or not pd.api.types.is_numeric_dtype(adjusted["adj"]):
        raise InputUnavailable("QFQ: explicit numeric per-bar adj required")
    if (pd.api.types.is_bool_dtype(adjusted["adj"])
            or pd.api.types.is_complex_dtype(adjusted["adj"])):
        raise InputUnavailable("QFQ: real adjustment factors required")
    factors = adjusted["adj"].to_numpy(dtype=float, na_value=np.nan)
    tolerance = parameters.adjustment_relative_tolerance
    if (not np.isfinite(factors).all() or (factors <= 0).any()
            or not np.isclose(factors[-1], 1.0, rtol=0, atol=tolerance)):
        raise InputUnavailable("QFQ: invalid factors or anchor factor is not one")
    for column in ("open", "high", "low", "close"):
        if not np.allclose(adjusted[column], raw[column] * factors, rtol=tolerance, atol=tolerance):
            raise InputUnavailable(f"QFQ: {column} does not match RAW times declared adj")
    for column in ("volume", "amount"):
        if not np.allclose(adjusted[column], raw[column], rtol=tolerance, atol=tolerance):
            raise InputUnavailable(f"QFQ: {column} must retain original traded values")
    multiplier = 100 if stock.volume_unit == "100-share lots" else 1
    volume_shares = raw["volume"].to_numpy(dtype=float) * multiplier
    if not np.isfinite(volume_shares).all():
        raise InputUnavailable("volume conversion overflow")
    average_price = raw["amount"].to_numpy(dtype=float) / volume_shares
    price_tolerance = parameters.turnover_price_tolerance
    if ((average_price < raw["low"].to_numpy() * (1 - price_tolerance)).any()
            or (average_price > raw["high"].to_numpy() * (1 + price_tolerance)).any()):
        raise InputUnavailable("RAW amount/volume price outside OHLC: verify declared units")
    adjusted["volume"] = volume_shares
    return adjusted.loc[:, list(BAR_COLUMNS) + ["adj"]]
