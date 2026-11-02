"""Offline VPA research core. No database, network or application bootstrap.

The parent QUANTAXIS package has bootstrap side effects. To use this core alone,
add QUANTAXIS/QAStrategy to sys.path and import vpa, as documented in README.md.
"""
from .contracts import Adjustment, AnalysisResult, Evidence, InputUnavailable, RunContext, StockInput, VPAEvent
from .parameters import VPAParameters
from .strategy import VPAStrategy

__all__ = [
    "Adjustment", "AnalysisResult", "Evidence", "InputUnavailable", "RunContext",
    "StockInput", "VPAEvent", "VPAParameters", "VPAStrategy",
]
