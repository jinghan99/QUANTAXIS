"""缠论结构与信号计算（v0.2 口径）。

模块划分
--------
- :mod:`params`  口径参数与 ``params_hash``
- :mod:`bars`    K 线与包含处理
- :mod:`fx`      分型
- :mod:`bi`      笔
- :mod:`zs`      中枢
- :mod:`trend`   走势类型
- :mod:`force`   力度与背驰度量
- :mod:`signals` 三类买卖点
- :mod:`engine`  全量分析入口
- :mod:`chart`   图表 / 表格数据导出

文档：``doc/chan/01-spec-v0.1.md``（v0.2 内容）。
"""
from __future__ import annotations

from .bars import NewBar, RawBar, remove_include, to_new_bars, validate_bars
from .bi import BI, find_bis
from .chart import CHART_SCHEMA_VERSION, to_chart_payload, to_table_rows
from .engine import ChanEngine, ChanResult, analyze
from .force import area, ema, macd
from .fx import FX, find_fxs
from .params import DEFAULT_PARAMS, ChanParams
from .signals import Signal, find_signals
from .trend import Trend, classify_trends
from .xd import XD, build_xds
from .zs import ZS, build_zs_seq, z_n

__all__ = [
    "ChanParams",
    "DEFAULT_PARAMS",
    "RawBar",
    "NewBar",
    "validate_bars",
    "remove_include",
    "to_new_bars",
    "FX",
    "find_fxs",
    "BI",
    "find_bis",
    "ZS",
    "build_zs_seq",
    "z_n",
    "XD",
    "build_xds",
    "Trend",
    "classify_trends",
    "ema",
    "macd",
    "area",
    "Signal",
    "find_signals",
    "ChanResult",
    "ChanEngine",
    "analyze",
    "to_chart_payload",
    "to_table_rows",
    "CHART_SCHEMA_VERSION",
]
