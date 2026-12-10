"""Validate 60-minute VPA bars with explicit bar times and daily QFQ factors.

Hourly bars are not daily bars: the `date` column is the completed bar end
(datetime), while `trade_date` is the trading day used for adjustment factors.
Daily QFQ factors are applied per trading day; volume stays in traded shares.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Protocol

import numpy as np
import pandas as pd

from .contracts import BAR_COLUMNS, InputUnavailable, SHANGHAI, validate_identity

INTRADAY_CLOSES = {(10, 30), (11, 30), (14, 0), (15, 0)}


class IntradayParameters(Protocol):
    minimum_bars: int
    maximum_bars: int
    adjustment_relative_tolerance: float
    turnover_price_tolerance: float


def prepare_intraday_bars(frame: pd.DataFrame, *, security_id: str,
                          parameters: IntradayParameters,
                          as_of_datetime: datetime | None = None) -> pd.DataFrame:
    """Return adjusted 60-minute bars; never invent missing bars or sessions."""
    validate_identity(security_id)
    required = {"datetime", "trade_date", "open", "high", "low", "close",
                "volume", "amount", "adj", "security_id"}
    if (not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique
            or not required.issubset(frame.columns)):
        raise InputUnavailable("intraday: required bar columns missing")
    current = as_of_datetime or datetime.now(SHANGHAI)
    if current.utcoffset() is None:
        raise InputUnavailable("intraday: as_of_datetime requires timezone")
    work = frame.copy(deep=True)
    work["bar_time"] = pd.to_datetime(work["datetime"], errors="coerce")
    if work["bar_time"].isna().any():
        raise InputUnavailable("intraday: invalid bar datetime")
    if work["bar_time"].dt.tz is None:
        work["bar_time"] = work["bar_time"].dt.tz_localize(SHANGHAI)
    else:
        work["bar_time"] = work["bar_time"].dt.tz_convert(SHANGHAI)
    # 数据源对同一时段（上午收盘）存在两种标签：11:30 或 13:00，且按证券互斥
    # 出现（2026-11-25：1481 只标 11:30、4092 只标 13:00，合计等于当日分钟线
    # 证券数）。这里把 13:00 归一到 11:30 再做重复与收盘时间校验；若某证券两种
    # 标签同时存在，归一后会命中去重校验并明确失败，不会静默合并。
    midday_alias = (work["bar_time"].dt.hour == 13) & (work["bar_time"].dt.minute == 0)
    if midday_alias.any():
        work.loc[midday_alias, "bar_time"] = (
            work.loc[midday_alias, "bar_time"] - pd.Timedelta(minutes=90))
    work = work.loc[work["bar_time"] <= current].copy()
    work = work.sort_values("bar_time").reset_index(drop=True)
    if work.empty:
        raise InputUnavailable("intraday: no completed bars in the requested window")
    if not parameters.minimum_bars <= len(work) <= parameters.maximum_bars:
        raise InputUnavailable(
            f"intraday: require {parameters.minimum_bars}..{parameters.maximum_bars} completed bars")
    if work["bar_time"].duplicated().any():
        raise InputUnavailable("intraday: duplicate bar times")
    if work["bar_time"].iloc[-1] > current:
        raise InputUnavailable("intraday: future bar excluded")
    if not work["security_id"].eq(security_id).all():
        raise InputUnavailable("intraday: market/security identity mismatch")
    for _, row in work.iterrows():
        hhmm = (row["bar_time"].hour, row["bar_time"].minute)
        if hhmm not in INTRADAY_CLOSES:
            raise InputUnavailable(f"intraday: unsupported 60-minute close {hhmm}")
    columns = ["open", "high", "low", "close", "volume", "amount"]
    matrix = work[columns].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(matrix).all() or (matrix <= 0).any():
        raise InputUnavailable("intraday: nonfinite/nonpositive OHLC, volume or amount")
    if ((work["high"] < work[["open", "low", "close"]].max(axis=1)).any()
            or (work["low"] > work[["open", "high", "close"]].min(axis=1)).any()):
        raise InputUnavailable("intraday: illegal OHLC")
    factors = work["adj"].to_numpy(dtype=float, na_value=np.nan)
    if (not np.isfinite(factors).all() or (factors <= 0).any()
            or not np.isclose(factors[-1], 1.0, rtol=0,
                              atol=parameters.adjustment_relative_tolerance)):
        raise InputUnavailable("intraday: invalid daily QFQ factors or last factor is not one")
    tolerance = parameters.adjustment_relative_tolerance
    average_price = work["amount"].to_numpy(dtype=float) / work["volume"].to_numpy(dtype=float)
    price_tolerance = parameters.turnover_price_tolerance
    if ((average_price < work["low"].to_numpy() * (1 - price_tolerance)).any()
            or (average_price > work["high"].to_numpy() * (1 + price_tolerance)).any()):
        raise InputUnavailable("intraday: RAW amount/volume price outside OHLC")
    for column in ("open", "high", "low", "close"):
        work[column] = work[column].astype(float) * factors
    work = work.astype({column: float for column in columns})
    work["adj"] = factors
    work["date"] = work["bar_time"]
    return work.loc[:, list(BAR_COLUMNS) + ["bar_time", "trade_date", "adj"]]
