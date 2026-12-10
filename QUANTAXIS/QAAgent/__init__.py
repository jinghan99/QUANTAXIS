"""只读 AI 研究助手（LangGraph 编排）。

本包只做 LLM 编排、工具白名单、审计记录与接口所需的契约；数据读取复用现有
``QAFetch`` / ``QASU`` 查询，不新增行情写入，不接触账户与下单能力。

图与模型客户端按需懒加载：未安装 ``langgraph`` / ``langchain-openai`` 时，
策略适配器仍可挂载并提供配置接口，聊天接口明确返回 ``unavailable``。
"""

from __future__ import annotations

__all__ = ["PROMPT_VERSION"]

from .contracts import PROMPT_VERSION  # noqa: E402
