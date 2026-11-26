"""图表数据导出（供前端绘制缠论元素）。

对应任务 ``P5-01``（结构 JSON schema）与 ``P5-02``（表格 schema）。

输出为纯 dict / JSON 可序列化结构，不依赖任何前端框架。
"""
from __future__ import annotations

from typing import Dict, List

from .engine import ChanResult
from .observe import OBSERVATION_VERSION, observation_hash

__all__ = ["to_chart_payload", "to_table_rows", "CHART_SCHEMA_VERSION"]

CHART_SCHEMA_VERSION = 1


def to_chart_payload(result: ChanResult) -> Dict[str, object]:
    """生成主图所需的全部图层数据。

    图层：bars / fx / bi / xd / zs / trends / signals。
    前端按 ``meta.schema_version`` 做兼容判断。
    """
    return {
        "meta": {
            "schema_version": CHART_SCHEMA_VERSION,
            "symbol": result.symbol,
            "freq": result.freq,
            "params_hash": result.params_hash,
            "observation_version": OBSERVATION_VERSION,
            "observation_hash": observation_hash(),
            "state": result.state,
            "notes": result.notes,
            "bars": len(result.bars_raw),
            "fx_count": len(result.fxs),
            "bi_count": len(result.bis),
            "xd_count": len(result.xds),
            "zs_count": len(result.zs_list),
            "signal_count": len(result.signals),
        },
        "bars": [
            {
                "dt": b.dt.isoformat(sep=" "),
                "open": round(b.open, 4),
                "high": round(b.high, 4),
                "low": round(b.low, 4),
                "close": round(b.close, 4),
                "vol": b.vol,
            }
            for b in result.bars_raw
        ],
        "new_bars": [
            {
                "dt": b.dt.isoformat(sep=" "),
                "high": round(b.high, 4),
                "low": round(b.low, 4),
                "n": len(b.elements),
            }
            for b in result.bars
        ],
        "fx": [
            {
                "dt": f.dt.isoformat(sep=" "),
                "mark": f.mark,
                "price": round(f.fx, 4),
                "strength": round(f.strength, 4),
                "grade": f.grade,
            }
            for f in result.fxs
        ],
        "bi": [
            {
                "sdt": b.sdt.isoformat(sep=" "),
                "edt": b.edt.isoformat(sep=" "),
                "direction": b.direction,
                "start": round(b.start_price, 4),
                "end": round(b.end_price, 4),
                "high": round(b.high, 4),
                "low": round(b.low, 4),
                "power": round(b.power_price, 4),
            }
            for b in result.bis
        ],
        "xd": [x.to_dict() for x in result.xds],
        "zs": [z.to_dict() for z in result.zs_list],
        "trends": [t.to_dict() for t in result.trends],
        "signals": [s.to_dict() for s in result.signals],
        "hist": _hist_to_raw(result),
        "dif": _line_to_raw(result, result.dif),
        "dea": _line_to_raw(result, result.dea),
    }


def _hist_to_raw(result: ChanResult) -> List[float]:
    """把按 NewBar 对齐的 MACD 柱展开到原始 K 线长度。"""
    return _line_to_raw(result, result.hist)


def _line_to_raw(result: ChanResult, line: List[float]) -> List[float]:
    """把按 NewBar 对齐的指标序列展开到原始 K 线长度（与 ``hist`` 同口径）。"""
    out: List[float] = []
    for nb, value in zip(result.bars, line):
        out.extend([round(value, 6)] * max(len(nb.elements), 1))
    if len(out) < len(result.bars_raw):
        out.extend([0.0] * (len(result.bars_raw) - len(out)))
    return out[: len(result.bars_raw)]


def to_table_rows(result: ChanResult) -> List[Dict[str, object]]:
    """生成“指标数据表格”：一行 = 一根 K 线。

    结构状态按时间向后填充，保证任意一根 K 线都能读到当时可见的结构。
    """
    rows: List[Dict[str, object]] = []

    bi_iter = iter(result.bis)
    cur_bi = next(bi_iter, None)
    zs_iter = iter(result.zs_list)
    cur_zs = next(zs_iter, None)

    for bar in result.bars_raw:
        while cur_bi is not None and cur_bi.edt < bar.dt:
            cur_bi = next(bi_iter, None)
        while cur_zs is not None and cur_zs.edt < bar.dt:
            cur_zs = next(zs_iter, None)

        zs_pos = ""
        zs_visible = cur_zs is not None and cur_zs.sdt <= bar.dt <= cur_zs.edt
        if zs_visible:
            if bar.close > cur_zs.zg:
                zs_pos = "above"
            elif bar.close < cur_zs.zd:
                zs_pos = "below"
            else:
                zs_pos = "inside"

        row = {
            "dt": bar.dt.isoformat(sep=" "),
            "open": round(bar.open, 4),
            "high": round(bar.high, 4),
            "low": round(bar.low, 4),
            "close": round(bar.close, 4),
            "vol": bar.vol,
            "bi_dir": cur_bi.direction if cur_bi else 0,
            "bi_power": round(cur_bi.power_price, 4) if cur_bi else 0.0,
            "zs_uid": cur_zs.uid if zs_visible else "",
            "zs_zg": round(cur_zs.zg, 4) if zs_visible else None,
            "zs_zd": round(cur_zs.zd, 4) if zs_visible else None,
            "zs_pos": zs_pos,
            "signals": [
                s.type
                for s in result.signals
                if s.dt == bar.dt
            ],
            "state": result.state,
        }
        rows.append(row)
    return rows
