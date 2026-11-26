"""Reusable forward-adjusted (QFQ) series construction.

The calculation is the project's existing QA factor formula. Callers own the
source/bars/actions evidence; this module only transforms verified rows.
"""
from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Iterable

import numpy as np
import pandas as pd

CANONICAL_COLLECTION = "stock_day_qfq_canonical"
CANONICAL_SNAPSHOT_ID = "dev-qfq-canonical"
CANONICAL_ALGORITHM = "QUANTAXIS._QA_data_stock_to_fq:qfq:v3-last-real-bar"
UNITS = {"price": "CNY", "vol": "100-share lots", "amount": "CNY"}


def digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def build_qfq_rows(bars: list[dict[str, Any]], actions: Iterable[dict[str, Any]],
                   anchor: str, snapshot_id: str, algorithm: str,
                   requested_end_date: str | None = None) -> list[dict[str, Any]]:
    """Build validated QFQ rows from stored RAW bars and corporate actions.

    The last bar is the anchor and must end with factor 1. Duplicate adjustment
    dates are rejected instead of silently aggregated.
    """
    from QUANTAXIS.QAData.data_fq import _QA_data_stock_to_fq
    if not bars:
        raise ValueError("QFQ requires real input bars.")
    actions = list(actions)
    requested_end = requested_end_date or anchor
    anchor = bars[-1]["date"]
    relevant = [a for a in actions if bars[0]["date"] <= a["date"] <= anchor and a["category"] == 1]
    dates = [a["date"] for a in relevant]
    if len(set(dates)) != len(dates):
        raise ValueError("Multiple adjustment events on a date need an explicit aggregation contract.")
    raw_columns = ["code", "date", "open", "high", "low", "close", "vol", "amount"]
    frame = pd.DataFrame(bars)[raw_columns].set_index("date", drop=False)
    events = pd.DataFrame(relevant, columns=["date", "category", "fenhong", "peigu", "peigujia", "songzhuangu"])
    events = events.set_index("date", drop=False)
    frame.index = pd.to_datetime(frame.index)
    events.index = pd.to_datetime(events.index)
    adjusted = _QA_data_stock_to_fq(frame, events, "qfq").sort_index()
    if list(adjusted["date"]) != list(frame["date"]):
        raise ValueError("QFQ date set changed.")
    values = adjusted[["open", "high", "low", "close", "adj"]]
    if not np.isfinite(values.to_numpy()).all() or (values <= 0).any().any():
        raise ValueError("QFQ contains missing, nonfinite or nonpositive values.")
    if abs(adjusted.iloc[-1]["adj"] - 1) > 1e-12:
        raise ValueError("QFQ anchor factor is not one.")
    raw_hash, event_hash = digest(bars), digest(actions)
    result = []
    for raw, (_, adjusted_row) in zip(bars, adjusted.iterrows()):
        row = dict(raw)
        row.update({key: float(adjusted_row[key]) for key in ("open", "high", "low", "close", "adj")})
        row.update(snapshot_id=snapshot_id, adjustment="qfq", anchor=anchor,
                   requested_end_date=requested_end, algorithm=algorithm,
                   raw_version=raw_hash, actions_version=event_hash, units=dict(UNITS))
        row["content_hash"] = digest(row)
        result.append(row)
    return result
