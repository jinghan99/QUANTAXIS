"""模型提供方配置的校验、合并与脱敏。

密钥按用户确认存放在共享 MongoDB 的 ``agent_settings`` 集合，读取接口永不
返回明文；保存时若前端未提交新密钥或提交掩码，则保留库内原值。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from .contracts import AgentUnavailable

PROVIDER_TYPES = {
    "openai_compatible": "OpenAI 兼容",
    "ollama": "Ollama 本地",
}
PROVIDER_TYPE_KEYS = tuple(PROVIDER_TYPES)
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
KEEP_KEY = "__KEEP__"
ALLOWED_TOP_KEYS = {"active", "providers", "remove"}
ALLOWED_PROVIDER_FIELDS = {
    "label", "type", "base_url", "model", "temperature",
    "max_steps", "timeout_s", "api_key",
}
DEFAULT_MAX_STEPS = 6
DEFAULT_TIMEOUT_S = 60


class SettingsError(ValueError):
    """配置不合法（映射为 HTTP 400）。"""


def mask_key(api_key: str | None) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "****"
    return f"{api_key[:4]}****{api_key[-4:]}"


def _text(value: Any, field: str, *, maximum: int, required: bool = True) -> str:
    if value is None:
        if required:
            raise SettingsError(f"{field} 不能为空")
        return ""
    if not isinstance(value, str):
        raise SettingsError(f"{field} 需为字符串")
    text = value.strip()
    if required and not text:
        raise SettingsError(f"{field} 不能为空")
    if len(text) > maximum:
        raise SettingsError(f"{field} 过长，最多 {maximum} 字符")
    return text


def _number(value: Any, field: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise SettingsError(f"{field} 需为数字")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{field} 需为数字") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise SettingsError(f"{field} 需为有限数字")
    if number < minimum or number > maximum:
        raise SettingsError(f"{field} 需在 {minimum}–{maximum} 之间")
    return number


def _integer(value: Any, field: str, *, minimum: int, maximum: int) -> int:
    number = _number(value, field, minimum=minimum, maximum=maximum)
    if int(number) != number:
        raise SettingsError(f"{field} 需为整数")
    return int(number)


def _base_url(value: Any, provider_type: str) -> str:
    text = _text(value, "base_url", maximum=300, required=provider_type == "openai_compatible")
    if not text:
        return DEFAULT_OLLAMA_BASE_URL
    parsed = urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SettingsError("base_url 需为 http:// 或 https:// 地址")
    return text.rstrip("/")


def normalize_provider(provider_id: str, payload: dict[str, Any],
                       existing: dict[str, Any] | None = None) -> dict[str, Any]:
    existing = existing or {}
    unknown = set(payload) - ALLOWED_PROVIDER_FIELDS
    if unknown:
        raise SettingsError(f"{provider_id} 含未知字段：{', '.join(sorted(unknown))}")

    provider = dict(existing)
    for key in ALLOWED_PROVIDER_FIELDS:
        if key in payload:
            provider[key] = payload[key]

    provider_type = provider.get("type") or "openai_compatible"
    if provider_type not in PROVIDER_TYPES:
        raise SettingsError(f"type 可选：{', '.join(PROVIDER_TYPE_KEYS)}")
    provider["type"] = provider_type
    provider["label"] = _text(provider.get("label") or provider_id, "label", maximum=40)
    provider["base_url"] = _base_url(provider.get("base_url"), provider_type)
    provider["model"] = _text(provider.get("model"), "model", maximum=120)
    provider["temperature"] = _number(provider.get("temperature", 0), "temperature",
                                      minimum=0, maximum=2)
    provider["max_steps"] = _integer(provider.get("max_steps", DEFAULT_MAX_STEPS),
                                     "max_steps", minimum=1, maximum=12)
    provider["timeout_s"] = _integer(provider.get("timeout_s", DEFAULT_TIMEOUT_S),
                                     "timeout_s", minimum=5, maximum=120)

    submitted_key = payload.get("api_key", None)
    keep = (submitted_key in (None, "", KEEP_KEY)
            or (isinstance(submitted_key, str) and "****" in submitted_key))
    if keep:
        api_key = str(existing.get("api_key") or "")
    else:
        api_key = _text(submitted_key, "api_key", maximum=300)
    if not api_key and provider_type == "openai_compatible":
        raise SettingsError("OpenAI 兼容提供方需要 api_key")
    provider["api_key"] = api_key
    return provider


def normalize_settings(payload: Any, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SettingsError("请求体需为 JSON 对象")
    unknown = set(payload) - ALLOWED_TOP_KEYS
    if unknown:
        raise SettingsError(f"含未知字段：{', '.join(sorted(unknown))}")

    existing = existing or {}
    providers = {pid: dict(item) for pid, item in (existing.get("providers") or {}).items()}
    submitted = payload.get("providers")
    if submitted is not None:
        if not isinstance(submitted, dict):
            raise SettingsError("providers 需为对象")
        for provider_id, item in submitted.items():
            if not isinstance(provider_id, str) or not provider_id.strip():
                raise SettingsError("提供方 ID 不能为空")
            if len(provider_id) > 32:
                raise SettingsError("提供方 ID 过长")
            if not isinstance(item, dict):
                raise SettingsError(f"{provider_id} 配置需为对象")
            providers[provider_id] = normalize_provider(
                provider_id, item, providers.get(provider_id))

    remove = payload.get("remove") or []
    if not isinstance(remove, list) or any(not isinstance(item, str) for item in remove):
        raise SettingsError("remove 需为提供方 ID 数组")
    for provider_id in remove:
        providers.pop(provider_id, None)

    if not providers:
        raise SettingsError("至少保留一个模型提供方")

    requested = payload.get("active")
    if requested is not None and requested not in providers:
        raise SettingsError("active 指向不存在的提供方")
    active = requested or existing.get("active")
    if not active or active not in providers:
        active = next(iter(providers))
    if providers[active].get("type") == "openai_compatible" and not providers[active].get("api_key"):
        raise SettingsError("当前提供方缺少 api_key")
    return {"active": active, "providers": providers}


def sanitize_settings(document: dict[str, Any] | None) -> dict[str, Any]:
    if not document:
        return {
            "environment": None, "active": None, "config_version": 0,
            "updated_at": None, "updated_by": None, "providers": {},
        }
    providers = {}
    for provider_id, item in (document.get("providers") or {}).items():
        providers[provider_id] = {
            "label": item.get("label") or provider_id,
            "type": item.get("type"),
            "base_url": item.get("base_url"),
            "model": item.get("model"),
            "temperature": item.get("temperature", 0),
            "max_steps": item.get("max_steps", DEFAULT_MAX_STEPS),
            "timeout_s": item.get("timeout_s", DEFAULT_TIMEOUT_S),
            "has_key": bool(item.get("api_key")),
            "key_hint": mask_key(item.get("api_key")),
        }
    return {
        "environment": document.get("environment"),
        "active": document.get("active"),
        "config_version": int(document.get("config_version") or 0),
        "updated_at": document.get("updated_at"),
        "updated_by": document.get("updated_by"),
        "providers": providers,
    }


def active_provider(document: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    if not document or not document.get("providers"):
        raise AgentUnavailable("尚未配置模型提供方，请先在“系统 → AI 模型”中配置")
    provider_id = document.get("active")
    provider = (document.get("providers") or {}).get(provider_id)
    if not provider:
        raise AgentUnavailable("当前生效的模型提供方不存在，请重新选择")
    if provider.get("type") == "openai_compatible" and not provider.get("api_key"):
        raise AgentUnavailable("当前模型提供方缺少 api_key")
    return provider_id, provider


def provider_snapshot(provider_id: str, provider: dict[str, Any],
                      config_version: int) -> dict[str, Any]:
    """运行记录里的模型快照，不含密钥。"""
    return {
        "provider_id": provider_id,
        "label": provider.get("label"),
        "type": provider.get("type"),
        "base_url": provider.get("base_url"),
        "model": provider.get("model"),
        "temperature": provider.get("temperature", 0),
        "config_version": config_version,
    }
