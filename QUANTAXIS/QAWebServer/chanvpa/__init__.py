"""ChanVPA HTTP 适配（只读）。"""
from __future__ import annotations

from .handlers import ChanVpaHandler, chanvpa_routes, validate_request

__all__ = ["ChanVpaHandler", "chanvpa_routes", "validate_request"]
