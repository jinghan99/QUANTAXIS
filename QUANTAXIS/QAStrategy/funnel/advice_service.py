"""漏斗建议卡编排：读取候选与日线，产出确定性卡片和历史回放。"""

from __future__ import annotations

from typing import Any

from QUANTAXIS.QAFetch.funnel.advice_inputs import FunnelAdviceInputs
from QUANTAXIS.QAStrategy.funnel.advice import (AdviceUnavailable, build_card,
                                                replay_for)


class FunnelAdviceService:
    def __init__(self, inputs: FunnelAdviceInputs):
        self.inputs = inputs

    def card(self, security_id: str, run_id: str | None = None,
             include_replay: bool = True) -> dict[str, Any]:
        run, candidate = self.inputs.resolve(security_id, run_id)
        as_of = (run.get("parameters") or {}).get("as_of_date")
        bars_payload = self.inputs.bars(security_id, as_of=as_of, limit=260)
        name = candidate.get("name") or "名称未采集"
        card = build_card(security_id=security_id, name=name, run=run,
                          candidate=candidate, bars=bars_payload["bars"])
        card["bars"] = {
            "snapshot_id": bars_payload["snapshot_id"],
            "first_date": bars_payload["first_date"],
            "last_date": bars_payload["last_date"],
            "count": bars_payload["count"],
        }
        if include_replay:
            card["replay"] = self.replay(security_id)
        return card

    def replay(self, security_id: str, horizon: int = 10) -> dict[str, Any]:
        history = self.inputs.history(security_id, limit=20)
        if not history:
            return replay_for([], [], horizon)
        bars_payload = self.inputs.bars(security_id, as_of=None, limit=600)
        return replay_for(history, bars_payload["bars"], horizon)


__all__ = ["AdviceUnavailable", "FunnelAdviceService"]
