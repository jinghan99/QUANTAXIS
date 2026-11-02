"""One-pass causal daily frames; the caller supplies already validated history."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable, Iterator

import numpy as np
import pandas as pd

from .contracts import json_value
from .features import calculate_features
from .parameters import VPAParameters
from .rules import advance_events, confirmed_pivots, observe_events, structure_at, summarize_outlook


def frames(bars: pd.DataFrame, parameters: VPAParameters,
           cancelled: Callable[[], bool] | None = None) -> Iterator[dict[str, Any]]:
    """Frames are emitted only after minimum history; no future structure is exposed."""
    feature_rows = calculate_features(bars, parameters)
    pivots = confirmed_pivots(feature_rows, parameters)
    events = []
    required = ("relative_volume", "relative_spread", "relative_body", "atr")
    for index in range(parameters.normalization_window, len(feature_rows)):
        if cancelled is not None and cancelled():
            return
        row = feature_rows.iloc[index]
        advance_events(events, row, index, parameters)
        if not all(pd.notna(row[key]) and np.isfinite(float(row[key])) for key in required):
            continue
        structure = structure_at(feature_rows, pivots, index, parameters)
        events.extend(observe_events(row, structure, index, parameters, events))
        if index + 1 < parameters.minimum_bars:
            continue
        recent = feature_rows.iloc[max(0, index + 1 - parameters.event_lookback)]["date"]
        current = {key: value if pd.notna(value) else None for key, value in row.items()}
        yield json_value({"date": row["date"], "bar_index": index, "features": current,
                          "structure": structure,
                          "outlook": summarize_outlook(events, structure, row, recent, parameters),
                          "events": [asdict(event) for event in events]})
