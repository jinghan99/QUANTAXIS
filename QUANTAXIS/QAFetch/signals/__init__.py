"""信号投递的只读输入（持仓、自选、VPA 扫描、漏斗候选、最后收盘价）。"""
from __future__ import annotations

from .inputs import (SECURITY_ID_RE, SignalsInputSource, normalize_security_id)

__all__ = ["SignalsInputSource", "normalize_security_id", "SECURITY_ID_RE"]
