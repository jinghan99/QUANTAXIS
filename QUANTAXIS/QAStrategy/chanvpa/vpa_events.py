"""VPA 事件流装配：复用现有 VPA 规则，产出评分层的最小观察视图。

职责边界：只做**适配**（策略层），不新增量价规则、不改 VPA 阈值。
规则本身仍在 ``QUANTAXIS/QAStrategy/vpa/rules.py``；这里只把事件对象
裁剪成 ``VpaObservation``，避免评分层依赖策略层的事件类。
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from QUANTAXIS.QAStrategy.vpa.rules import (
    advance_events,
    confirmed_pivots,
    observe_events,
    structure_at,
)

from QUANTAXIS.QAIndicator.chanvpa.scoring import VpaObservation

__all__ = ["build_observations"]
_REQUIRED = ("relative_volume", "relative_spread", "relative_body", "atr")


def build_observations(features: pd.DataFrame, parameters: Any) -> tuple[VpaObservation, ...]:
    """按 VPA 现有规则逐根推进事件，并裁剪为评分所需字段。"""
    pivots = confirmed_pivots(features, parameters)
    events: list[Any] = []
    for index in range(parameters.normalization_window, len(features)):
        row = features.iloc[index]
        advance_events(events, row, index, parameters)
        if not all(pd.notna(row[key]) and np.isfinite(float(row[key])) for key in _REQUIRED):
            continue
        structure = structure_at(features, pivots, index, parameters)
        events.extend(observe_events(row, structure, index, parameters, events, features))

    observations: list[VpaObservation] = []
    for event in events:
        bar_index = int(event.evidence.get("bar_index", -1))
        observations.append(
            VpaObservation(
                kind=str(event.kind),
                direction=str(event.direction),
                index=bar_index,
                observed_on=event.observed_on,
                status=str(event.status),
                confirmed_on=event.confirmed_on,
                evidence={"event_id": event.event_id, "reference": event.reference},
            )
        )
    return tuple(observations)
