"""缠论策略层（最小闭环）。

模块
----
- :mod:`costs`   费用模型与涨跌停价
- :mod:`broker`  账户、持仓、T+1 / 整手 / 涨跌停撮合
- :mod:`backtest` 信号 → 仓位 → 撮合 → 绩效
- :mod:`metrics` 绩效统计

依赖：``QUANTAXIS.QAIndicator.chan`` 的结构与信号结果。
"""
from __future__ import annotations

from .backtest import BacktestResult, StrategyConfig, run_backtest
from .broker import Account, Broker, Position, Trade
from .costs import FeeModel, limit_prices
from .metrics import Metrics, compute_metrics
from .profiles import PROFILES, trading_params, tuned_v1
from .resonance import ResonanceSignal, resonance_signals, summarize

__all__ = [
    "FeeModel",
    "limit_prices",
    "Position",
    "Trade",
    "Account",
    "Broker",
    "StrategyConfig",
    "BacktestResult",
    "run_backtest",
    "Metrics",
    "compute_metrics",
    "trading_params",
    "tuned_v1",
    "PROFILES",
    "ResonanceSignal",
    "resonance_signals",
    "summarize",
]
