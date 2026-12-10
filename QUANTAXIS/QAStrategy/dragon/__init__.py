"""Dragon strategy package (read-only research, no trading)."""
from __future__ import annotations

from .backtest import BacktestResult, run_backtest
from .contracts import (STATUSES, STATUS_LABELS, STAGES, STRATEGY_ID,
                        DragonConflict, DragonInputError, DragonUnavailable,
                        ScanRequest)
from .insight import build_insight
from .parameters import DragonParameters
from .scan import DragonScanner

__all__ = [
    "BacktestResult",
    "DragonConflict",
    "DragonInputError",
    "DragonParameters",
    "DragonScanner",
    "DragonUnavailable",
    "STAGES",
    "STATUSES",
    "STATUS_LABELS",
    "STRATEGY_ID",
    "ScanRequest",
    "build_insight",
    "run_backtest",
]
