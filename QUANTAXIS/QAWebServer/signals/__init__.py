"""信号消息中心 HTTP 适配（``/signals/*``）。"""
from __future__ import annotations

from .handlers import signal_routes

__all__ = ["signal_routes"]
