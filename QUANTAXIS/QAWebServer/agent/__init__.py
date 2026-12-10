"""Agent 研究助手的 HTTP 适配器（挂载到主后端 18089）。"""

from __future__ import annotations

from .handlers import agent_routes

__all__ = ["agent_routes"]
