"""Research funnel components; package imports do not fetch or persist data.

The parent QUANTAXIS application has its own bootstrap side effects. The isolated
dev entry explicitly composes real packages through run._funnel_packages and
supplies their dependencies. See README.md and source_manifest.json for details.
"""
from .contracts import (
    CandidateResult, Evidence, FundamentalInput, InputCancelled, InputUnavailable, MarketInput,
    ProbabilityInput, RunContext, ScanResult, SectorInput, SpecialOverlay, StockInput,
)
from .parameters import FunnelParameters
from .funnel import FunnelScanner

__all__ = [
    "CandidateResult", "Evidence", "FundamentalInput", "FunnelParameters",
    "FunnelScanner", "InputCancelled", "InputUnavailable", "MarketInput", "ProbabilityInput",
    "RunContext", "ScanResult", "SectorInput", "SpecialOverlay", "StockInput",
]
