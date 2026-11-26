"""ChanVPA 测试用合成特征序列（纯构造，不连库）。"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional, Sequence

import pandas as pd


def make_features(
    closes: Sequence[float],
    *,
    volumes: Optional[Sequence[float]] = None,
    relative_volume: Optional[Sequence[float]] = None,
    bodies: Optional[Sequence[float]] = None,
    close_locations: Optional[Sequence[float]] = None,
    start: date = date(2024, 1, 1),
) -> pd.DataFrame:
    """由收盘价构造一组合法 OHLCV + VPA 特征行。"""
    count = len(closes)
    if count == 0:
        raise ValueError("closes 不能为空")
    days = [start + timedelta(days=index) for index in range(count)]
    volume_values = list(volumes) if volumes is not None else [1000.0] * count
    rvol = list(relative_volume) if relative_volume is not None else [1.0] * count
    body_values = list(bodies) if bodies is not None else None
    locations = list(close_locations) if close_locations is not None else None

    records = []
    for index, close in enumerate(closes):
        previous = closes[index - 1] if index else close
        body = body_values[index] if body_values is not None else abs(close - previous)
        high = max(close, previous) + 0.05
        low = min(close, previous) - 0.05
        spread = high - low
        location = locations[index] if locations is not None else (close - low) / spread
        records.append({
            "date": days[index],
            "open": previous,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume_values[index],
            "amount": volume_values[index] * close,
            "spread": spread,
            "body": body,
            "previous_close": previous,
            "relative_volume": rvol[index],
            "relative_spread": 1.0,
            "relative_body": 1.0,
            "body_fraction": body / spread,
            "upper_wick_fraction": 0.0,
            "lower_wick_fraction": 0.0,
            "close_location": location,
            "atr": 0.1,
            "single_price_bar": False,
        })
    return pd.DataFrame.from_records(records)
