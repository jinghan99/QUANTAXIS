"""AI 研究助手 HTTP 适配器（只读）。

挂载时只初始化 ``agent_*`` 四个集合的索引；未安装 LangGraph 依赖时，
配置与健康接口仍可用，聊天接口明确返回 ``unavailable``。
"""

from __future__ import annotations

import logging

from QUANTAXIS.QAAgent.service import AgentService
from QUANTAXIS.QASU.agent.repository import AgentRepository
from QUANTAXIS.QAWebServer.agent.handlers import agent_routes

LOGGER = logging.getLogger(__name__)


def mount(database, **_options):
    from QUANTAXIS.QAUtil.runtime_env import current_environment

    environment = current_environment()
    repository = AgentRepository(database, environment=environment)
    repository.initialize()
    service = AgentService(repository, environment=environment)
    LOGGER.info("AI research assistant mounted (read-only)")

    def close():
        service.close()

    return {
        "routes": agent_routes(service),
        "close": close,
        "service": service,
        "repository": repository,
    }
