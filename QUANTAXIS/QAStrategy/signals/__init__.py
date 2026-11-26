"""信号消息编排（跨策略）。

- :mod:`contracts` 消息模型/分类目录/设置校验
- :mod:`service`   收集 → 过滤 → 幂等投递
- :mod:`risk`      持仓止损/止盈规则（各策略的消息转换在 ``QAStrategy/<id>/signals.py``）
"""
from __future__ import annotations

from .contracts import (CATALOG, SCOPES, SEVERITIES, SignalMessage, catalog,
                        default_settings, merge_settings, validate_settings)
from .service import SignalDeliveryService, SignalUnavailable

__all__ = [
    "CATALOG", "SCOPES", "SEVERITIES", "SignalMessage", "catalog",
    "default_settings", "merge_settings", "validate_settings",
    "SignalDeliveryService", "SignalUnavailable",
]
