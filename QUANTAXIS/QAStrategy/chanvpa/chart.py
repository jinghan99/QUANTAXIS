"""ChanVPA 图表契约：K 线 + 缠论图层 + VPA 事件标记（只读、纯装配）。

结构图层直接复用 ``QAIndicator.chan.chart.to_chart_payload``；本模块只做
字段裁剪与事件中文标签映射，不复制绘图或结构计算。
"""
from __future__ import annotations

from typing import Any

from QUANTAXIS.QAIndicator.chan.chart import to_chart_payload

from .strategy import ChanVpaAnalysis

__all__ = ["build_chart"]

from .vpa_labels import select_vpa_events  # noqa: E402

_MAX_MARKERS = 40


def _bars(analysis: ChanVpaAnalysis) -> list[dict[str, Any]]:
    return [
        {
            "date": bar.dt.date().isoformat(),
            "open": round(float(bar.open), 4),
            "high": round(float(bar.high), 4),
            "low": round(float(bar.low), 4),
            "close": round(float(bar.close), 4),
            "vol": float(bar.vol),
            "amount": float(bar.amount),
        }
        for bar in analysis.bars
    ]


def _markers(analysis: ChanVpaAnalysis) -> tuple[list[dict[str, Any]], bool]:
    rows, truncated = select_vpa_events(analysis.observations, limit=_MAX_MARKERS)
    rows.reverse()
    return rows, truncated


def build_chart(analysis: ChanVpaAnalysis) -> dict[str, Any]:
    """生成页面主图数据；没有结构结果时返回空图层与原因。"""
    if analysis.chan_result is None:
        return {
            "status": "unavailable",
            "reason": "缺少结构结果，无法绘制图表",
            "bars": _bars(analysis),
            "chan": None,
            "vpa": {"events": [], "truncated": False},
            "meta": {"price_basis": "qfq", "volume_unit": "shares"},
        }
    payload = to_chart_payload(analysis.chan_result)
    markers, truncated = _markers(analysis)
    note = "结构：前复权；" + str(analysis.meta.get("chan_params_hash") or "")
    return {
        "status": "available",
        "bars": _bars(analysis),
        "chan": {
            "fx": payload.get("fx", []),
            "bi": payload.get("bi", []),
            "xd": payload.get("xd", []),
            "zs": payload.get("zs", []),
            "signals": [
                {"dt": item.get("dt"), "direction": item.get("direction"),
                 "text": item.get("type")}
                for item in payload.get("signals", [])
            ],
            "adjustment": "qfq",
            "note": note,
        },
        "vpa": {"events": markers, "truncated": truncated},
        "meta": {
            "schema_version": 1,
            "price_basis": "qfq",
            "volume_unit": "shares",
            "bars": len(analysis.bars),
            "first_date": analysis.bars[0].dt.date().isoformat() if analysis.bars else None,
            "last_date": analysis.bars[-1].dt.date().isoformat() if analysis.bars else None,
        },
    }
