"""R1：逐根回放的紧凑快照（服务端按 ``as_of`` 重算，不做前端切片）。

输出结构
--------
- ``events``：全量事件（每条带 ``confirmed_on``），前端按游标过滤；
- ``steps``：每个 ``as_of`` 的紧凑快照（概率、事件 id、权益），体积可控；
- ``meta``：窗口、版本、口径说明。

PIT 保证
--------
每个 step 都调用 ``build_insight(..., as_of=i)``，内部把 K 线截断到 ``i``，
因此结构、事件、概率都不会读到未来数据。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Sequence

from .insight import MIN_BARS, build_insight

__all__ = ["build_replay", "MAX_REPLAY_WINDOW", "DEFAULT_REPLAY_WINDOW"]

DEFAULT_REPLAY_WINDOW = 120
MAX_REPLAY_WINDOW = 500


def build_replay(
    bars: Sequence[Any],
    query: Dict[str, Any],
    symbol: str,
    window: int = DEFAULT_REPLAY_WINDOW,
) -> dict:
    """生成逐根回放快照；``window`` 为最后 N 根 bar。"""
    if window < 1 or window > MAX_REPLAY_WINDOW:
        raise ValueError(f"window 需在 1~{MAX_REPLAY_WINDOW}")
    total = len(bars)
    if total <= MIN_BARS:
        raise ValueError(f"K 线仅 {total} 根，至少需要 {MIN_BARS + 1} 根才能回放")

    start_index = max(MIN_BARS - 1, total - window)
    steps: List[dict] = []
    catalog: Dict[str, dict] = {}
    for index in range(start_index, total):
        snapshot = build_insight(bars, query, symbol, as_of=index)
        for event in snapshot["events"]["items"]:
            catalog.setdefault(event["event_id"], event)
        as_of = snapshot["meta"]["as_of"]
        compact: Dict[str, Any] = {
            "as_of": as_of,
            "index": index,
            "probability": snapshot["probability"],
            "structure": snapshot["meta"].get("structure_counts"),
            "events": [],
            "equity": (snapshot.get("backtest") or {}).get("equity_curve", [])[-1]
            if (snapshot.get("backtest") or {}).get("equity_curve")
            else None,
        }
        compact["events"] = [
            event["event_id"]
            for event in snapshot["events"]["items"]
            if (event.get("confirmed_on") or "") and event["confirmed_on"] <= as_of
        ]
        steps.append(compact)

    return {
        "status": "available",
        "meta": {
            "symbol": symbol,
            "window": len(steps),
            "requested_window": window,
            "start": steps[0]["as_of"] if steps else None,
            "end": steps[-1]["as_of"] if steps else None,
            "bars": total,
            "observation_version": "obs-v1",
            "pit": "每个 step 以 as_of 截断重算，禁止前端切片冒充回放",
            "note": "本地逐根浏览，不是收益预测；概率为样本内历史频率",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        },
        "events": [
            catalog[key]
            for key in sorted(catalog, key=lambda k: (catalog[k].get("confirmed_on") or "", k))
        ],
        "steps": steps,
    }
