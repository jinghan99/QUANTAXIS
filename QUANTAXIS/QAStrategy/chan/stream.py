"""Wave 2：流式信号簿（保留“曾经确认过”的信号）。

背景
----
回测默认消费窗口末端的最终结构；但实盘在任意 as_of 只能看到当时的结果。
两者不一致时，最终结构里消失的信号（多为亏损单）会被回测静默丢弃。

本模块按 ``as_of`` 逐点重算，把**首次确认**的信号记入账簿；后续结构改写
只标记 ``superseded``，不移除。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, List

__all__ = ["StreamSignals", "collect_streaming_signals"]


@dataclass
class StreamSignals:
    """按 (type, dt) 去重的信号簿。"""

    signals: List[object] = field(default_factory=list)
    first_seen: dict = field(default_factory=dict)
    confirmed: set = field(default_factory=set)
    superseded: set = field(default_factory=set)

    def ingest(self, snapshot_signals: Iterable, final_keys: set | None = None) -> List[object]:
        added = []
        for signal in snapshot_signals:
            key = (getattr(signal, "type", ""), getattr(signal, "dt", None))
            if key in self.first_seen:
                continue
            self.first_seen[key] = signal
            self.signals.append(signal)
            added.append(signal)
        if final_keys is not None:
            for key in list(self.first_seen):
                if key not in final_keys:
                    self.superseded.add(key)
        return added

    def to_list(self) -> List[object]:
        return list(self.signals)


def collect_streaming_signals(
    bars: Iterable,
    params,
    analyze_fn: Callable,
    min_history: int = 250,
    step: int = 1,
) -> StreamSignals:
    """逐点重算并累积信号；``step`` 用于抽样（生产建议 1）。"""
    bars = list(bars)
    book = StreamSignals()
    total = len(bars)
    if total <= min_history:
        return book
    for index in range(min_history, total, max(int(step), 1)):
        snapshot = analyze_fn(bars[: index + 1], params)
        book.ingest(snapshot.signals)
    # 最终结构，用于标记哪些信号后来被改写
    final = analyze_fn(bars, params)
    final_keys = {
        (getattr(s, "type", ""), getattr(s, "dt", None))
        for s in final.signals
    }
    book.ingest(final.signals, final_keys=final_keys)
    return book


def persistence_enabled() -> bool:
    """是否启用流式口径（环境变量 ``QA_PERSISTENCE``）。"""
    import os

    return os.environ.get("QA_PERSISTENCE", "").strip().lower() in (
        "1", "true", "incremental", "stream",
    )


def output_suffix() -> str:
    return "_incremental" if persistence_enabled() else ""


def build_stream_results(results, params, step: int = 10, analyze_fn=None):
    """把最终结构结果替换为「流式簿」信号集，返回 (新结果字典, 改写统计)。"""
    import dataclasses

    from ...QAIndicator.chan.engine import analyze as default_analyze

    analyze_fn = analyze_fn or (lambda bars, p: default_analyze(list(bars), p))
    out = {}
    superseded = {}
    for symbol, res in results.items():
        bars = list(res.bars_raw)
        book = collect_streaming_signals(bars, params, analyze_fn, step=step)
        out[symbol] = dataclasses.replace(res, signals=book.to_list())
        superseded[symbol] = len(book.superseded)
    return out, superseded


def maybe_stream_results(results, params, step: int = 10):
    """按环境变量决定是否转换；返回 (结果, 改写统计或 None)。"""
    if not persistence_enabled():
        return results, None
    return build_stream_results(results, params, step=step)
