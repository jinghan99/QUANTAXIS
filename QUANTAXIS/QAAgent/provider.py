"""模型客户端工厂与连通性探测。

只支持 OpenAI 兼容接口（含 DeepSeek、通义兼容口）与 Ollama 的
OpenAI 兼容端点；密钥只在本模块内使用，不写日志、不回传接口。
"""

from __future__ import annotations

import time
from typing import Any

from .contracts import AgentProviderError, AgentUnavailable

OLLAMA_PLACEHOLDER_KEY = "ollama"


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "****")
    return text


def build_chat_model(provider: dict[str, Any]):
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:  # pragma: no cover - 取决于部署环境
        raise AgentUnavailable(
            "未安装 AI 依赖，请使用 .venv-agent 启动后端并安装 requirements-agent.txt") from exc

    provider_type = provider.get("type")
    api_key = str(provider.get("api_key") or "")
    if provider_type == "ollama":
        api_key = api_key or OLLAMA_PLACEHOLDER_KEY
    if not api_key:
        raise AgentUnavailable("当前模型提供方缺少 api_key")
    model = provider.get("model")
    if not model:
        raise AgentUnavailable("当前模型提供方缺少 model")
    try:
        return ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=provider.get("base_url"),
            temperature=float(provider.get("temperature") or 0),
            timeout=float(provider.get("timeout_s") or 60),
            max_retries=1,
            max_tokens=2048,
        )
    except Exception as exc:  # noqa: BLE001 - 配置错误需要显式返回
        raise AgentProviderError(
            _redact(f"创建模型客户端失败：{type(exc).__name__}: {exc}", api_key)) from exc


def probe(provider: dict[str, Any]) -> dict[str, Any]:
    """一次最小调用，验证地址、模型名与密钥；失败返回事实错误。"""
    from langchain_core.messages import HumanMessage

    api_key = str(provider.get("api_key") or "")
    model = build_chat_model(provider)
    started = time.monotonic()
    try:
        response = model.invoke(
            [HumanMessage(content="连通性测试，请只回复 OK")],
            config={"configurable": {"max_tokens": 16}},
        )
    except Exception as exc:  # noqa: BLE001 - 外部服务失败需原样报告
        raise AgentProviderError(
            _redact(f"{type(exc).__name__}: {exc}", api_key)) from exc
    elapsed = int((time.monotonic() - started) * 1000)
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = "".join(str(part) for part in content)
    return {
        "status": "available",
        "provider_id": provider.get("label") or provider.get("model"),
        "model": provider.get("model"),
        "latency_ms": elapsed,
        "reply_preview": str(content)[:80],
    }
