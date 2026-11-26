"""信号消息契约：跨策略统一消息模型、分类目录与设置校验。

职责边界（AGENTS.md §4.1）：

- 本模块只定义消息结构、分类目录、严重度与设置校验，不读取也不写入数据库；
- 各策略的「信号 → 消息」转换在 ``QAStrategy/<strategy>/signals.py``；
- 持久化在 ``QASU.signals.repository``；HTTP 适配在 ``QAWebServer.signals``。

消息语义
--------
- 一条消息 = 某个策略在某个数据日对某只证券产生的一个可投递信号；
- ``message_id`` 由 环境+渠道+证券+信号类型+信号日期 决定，重复投递是幂等 upsert，
  已读状态不会因为每日重算被清空；
- ``as_of`` 是投递时的数据日（最后完整交易日），``signal_date`` 是信号自身的
  观察/确认日期，二者不混用，避免把旧信号冒充为今日信号。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, Mapping, Optional

__all__ = [
    "SEVERITIES",
    "SEVERITY_ORDER",
    "CHANNELS",
    "SCOPES",
    "CATALOG",
    "catalog",
    "SignalSettingsError",
    "default_settings",
    "validate_settings",
    "merge_settings",
    "sanitize",
    "SignalMessage",
    "message_id",
    "RULE_VERSION",
]

RULE_VERSION = "signal_delivery_v1"

SEVERITIES = ("info", "warning", "critical")
SEVERITY_ORDER = {"info": 1, "warning": 2, "critical": 3}
CHANNELS = ("chan", "vpa", "risk", "funnel")
SCOPES = ("position", "watchlist", "other")

#: 渠道与信号类型目录（后端与前端共用的唯一权威定义）。
CATALOG: Dict[str, Dict[str, Any]] = {
    "chan": {
        "label": "缠论信号",
        "description": "日线买卖点（B1/B2/B3/S1/S2/S3），按最后完整交易日重算",
        "types": {
            "B1": "一买",
            "B2": "二买",
            "B3": "三买",
            "S1": "一卖",
            "S2": "二卖",
            "S3": "三卖",
        },
        "params": {
            "basis": {"label": "中枢基准", "type": "choice", "choices": ["bi", "xd"], "default": "bi"},
            "lookback_bars": {"label": "确认信号回溯（根）", "type": "int", "min": 1, "max": 60, "default": 10},
            "pending_bars": {"label": "待确认信号回溯（根）", "type": "int", "min": 1, "max": 30, "default": 5},
        },
    },
    "vpa": {
        "label": "VPA 量价信号",
        "description": "全市场日线量价扫描的偏多/偏空判定与数据日方向性事件",
        "types": {
            "vpa_bullish": "量价偏多",
            "vpa_bearish": "量价偏空",
            "vpa_event": "数据日量价事件",
        },
        "params": {
            "timeframe": {"label": "周期", "type": "choice", "choices": ["day"], "default": "day"},
        },
    },
    "risk": {
        "label": "止损止盈",
        "description": "持仓的止损/止盈触发：优先使用已记录的计划价，否则使用设置的百分比阈值",
        "types": {"stop_loss": "止损提醒", "take_profit": "止盈提醒"},
        "params": {
            "stop_loss_pct": {"label": "止损阈值（%）", "type": "float", "min": 0.1, "max": 50.0, "default": 8.0},
            "take_profit_pct": {"label": "止盈阈值（%）", "type": "float", "min": 0.1, "max": 200.0, "default": 15.0},
        },
    },
    "funnel": {
        "label": "漏斗信号",
        "description": "最近一次已完成漏斗扫描的买入/观察候选（研究用途）",
        "types": {"funnel_buy": "漏斗买入候选", "funnel_watch": "漏斗观察候选"},
        "params": {
            "max_candidates": {"label": "候选上限", "type": "int", "min": 1, "max": 1000, "default": 200},
        },
    },
}

SCOPE_LABELS = {"position": "持仓", "watchlist": "自选", "other": "其他（全市场扫描）"}
SEVERITY_LABELS = {"info": "提示", "warning": "警示", "critical": "重要"}


class SignalSettingsError(ValueError):
    """设置不合法（HTTP 400），不静默回退默认值。"""


def catalog() -> Dict[str, Any]:
    """返回只读语义的目录副本（供 ``GET /signals/settings`` 渲染开关）。"""
    return {
        "channels": {
            key: {
                "label": value["label"],
                "description": value["description"],
                "types": [{"value": t, "label": label} for t, label in value["types"].items()],
                "params": value["params"],
            }
            for key, value in CATALOG.items()
        },
        "scopes": [{"value": key, "label": label} for key, label in SCOPE_LABELS.items()],
        "severities": [{"value": key, "label": SEVERITY_LABELS[key]} for key in SEVERITIES],
    }


def sanitize(value: Any) -> Any:
    """把值转换为 BSON 可存储的 JSON 值；非有限浮点显式置空而不是写入 NaN。"""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item") and callable(value.item):  # numpy 标量
        return sanitize(value.item())
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(key): sanitize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize(item) for item in value]
    return value


@dataclass(frozen=True)
class SignalMessage:
    """一条待投递的信号消息（不含环境与投递状态，由仓库层补齐）。"""

    channel: str
    signal_type: str
    scope: str
    security_id: str
    as_of: str
    title: str
    summary: str
    severity: str = "info"
    direction: str = "neutral"
    name: str = ""
    observed_on: Optional[str] = None
    confirmed_on: Optional[str] = None
    link: str = ""
    metrics: Dict[str, Any] = field(default_factory=dict)
    source: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.channel not in CATALOG:
            raise ValueError(f"未知渠道：{self.channel}")
        if self.signal_type not in CATALOG[self.channel]["types"]:
            raise ValueError(f"{self.channel} 不支持信号类型：{self.signal_type}")
        if self.scope not in SCOPES:
            raise ValueError(f"未知范围：{self.scope}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"未知严重度：{self.severity}")
        if not self.security_id:
            raise ValueError("security_id 不能为空")

    @property
    def signal_date(self) -> str:
        return self.confirmed_on or self.observed_on or self.as_of

    def key(self, environment: str) -> str:
        return message_id(environment, self.channel, self.security_id,
                          self.signal_type, self.signal_date)

    def to_document(self, environment: str) -> Dict[str, Any]:
        key = self.key(environment)
        return {
            "_id": key,
            "message_id": key,
            "environment": environment,
            "channel": self.channel,
            "channel_label": CATALOG[self.channel]["label"],
            "signal_type": self.signal_type,
            "signal_label": CATALOG[self.channel]["types"][self.signal_type],
            "severity": self.severity,
            "direction": self.direction,
            "scope": self.scope,
            "scope_label": SCOPE_LABELS[self.scope],
            "security_id": self.security_id,
            "name": self.name or "",
            "as_of": self.as_of,
            "observed_on": self.observed_on,
            "confirmed_on": self.confirmed_on,
            "signal_date": self.signal_date,
            "title": self.title,
            "summary": self.summary,
            "metrics": sanitize(self.metrics),
            "link": self.link,
            "source": sanitize(self.source),
            "rule_version": RULE_VERSION,
        }


def message_id(environment: str, channel: str, security_id: str,
               signal_type: str, signal_date: str) -> str:
    """稳定消息主键；同一信号无论重算多少次都落到同一条消息。"""
    return f"{environment}|{channel}|{security_id}|{signal_type}|{signal_date}"


def default_settings() -> Dict[str, Any]:
    return {
        "channels": {
            channel: {
                "enabled": True,
                "types": {name: True for name in spec["types"]},
                "params": {key: value["default"] for key, value in spec["params"].items()},
            }
            for channel, spec in CATALOG.items()
        },
        "scopes": {"position": True, "watchlist": True, "other": False},
        "severity_min": "info",
    }


def _number(spec: Mapping[str, Any], value: Any, path: str):
    kind = spec["type"]
    if isinstance(value, bool):
        raise SignalSettingsError(f"{path} 需为数字")
    try:
        number = int(value) if kind == "int" else float(value)
    except (TypeError, ValueError) as exc:
        raise SignalSettingsError(f"{path} 需为数字") from exc
    if kind == "int" and number != float(value):
        raise SignalSettingsError(f"{path} 需为整数")
    if not spec["min"] <= number <= spec["max"]:
        raise SignalSettingsError(f"{path} 需在 {spec['min']}~{spec['max']}")
    return number


def _validate_channel_params(channel: str, params: Any) -> Dict[str, Any]:
    spec = CATALOG[channel]["params"]
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise SignalSettingsError(f"channels.{channel}.params 需为对象")
    unknown = set(params) - set(spec)
    if unknown:
        raise SignalSettingsError(
            f"channels.{channel}.params 含未知字段：{', '.join(sorted(unknown))}")
    cleaned: Dict[str, Any] = {}
    for key, value in params.items():
        rule = spec[key]
        if rule["type"] == "choice":
            if value not in rule["choices"]:
                raise SignalSettingsError(
                    f"channels.{channel}.params.{key} 可选：{rule['choices']}")
            cleaned[key] = value
        else:
            cleaned[key] = _number(rule, value, f"channels.{channel}.params.{key}")
    return cleaned


def merge_settings(current: Mapping[str, Any] | None,
                   payload: Mapping[str, Any]) -> Dict[str, Any]:
    """把 ``payload`` 深合并到 ``current`` 之上，任何未知字段都显式报错。"""
    if not isinstance(payload, Mapping):
        raise SignalSettingsError("设置需为 JSON 对象")
    base = _normalize_settings(current or default_settings())
    unknown = set(payload) - {"channels", "scopes", "severity_min"}
    if unknown:
        raise SignalSettingsError(f"未知设置字段：{', '.join(sorted(unknown))}")
    result = _normalize_settings(base)

    if "channels" in payload:
        channels = payload["channels"]
        if not isinstance(channels, Mapping):
            raise SignalSettingsError("channels 需为对象")
        unknown_channels = set(channels) - set(CATALOG)
        if unknown_channels:
            raise SignalSettingsError(
                f"未知渠道：{', '.join(sorted(unknown_channels))}")
        for channel, change in channels.items():
            if not isinstance(change, Mapping):
                raise SignalSettingsError(f"channels.{channel} 需为对象")
            extra = set(change) - {"enabled", "types", "params"}
            if extra:
                raise SignalSettingsError(
                    f"channels.{channel} 含未知字段：{', '.join(sorted(extra))}")
            target = result["channels"][channel]
            if "enabled" in change:
                if not isinstance(change["enabled"], bool):
                    raise SignalSettingsError(f"channels.{channel}.enabled 需为布尔值")
                target["enabled"] = change["enabled"]
            if "types" in change:
                types = change["types"]
                if not isinstance(types, Mapping):
                    raise SignalSettingsError(f"channels.{channel}.types 需为对象")
                unknown_types = set(types) - set(CATALOG[channel]["types"])
                if unknown_types:
                    raise SignalSettingsError(
                        f"{channel} 未知信号类型：{', '.join(sorted(unknown_types))}")
                for name, enabled in types.items():
                    if not isinstance(enabled, bool):
                        raise SignalSettingsError(f"channels.{channel}.types.{name} 需为布尔值")
                    target["types"][name] = enabled
            if "params" in change:
                target["params"].update(_validate_channel_params(channel, change["params"]))

    if "scopes" in payload:
        scopes = payload["scopes"]
        if not isinstance(scopes, Mapping):
            raise SignalSettingsError("scopes 需为对象")
        unknown_scopes = set(scopes) - set(SCOPES)
        if unknown_scopes:
            raise SignalSettingsError(f"未知投递范围：{', '.join(sorted(unknown_scopes))}")
        for scope, enabled in scopes.items():
            if not isinstance(enabled, bool):
                raise SignalSettingsError(f"scopes.{scope} 需为布尔值")
            result["scopes"][scope] = enabled

    if "severity_min" in payload:
        value = payload["severity_min"]
        if value not in SEVERITIES:
            raise SignalSettingsError(f"severity_min 可选：{SEVERITIES}")
        result["severity_min"] = value

    if not any(result["scopes"].values()):
        raise SignalSettingsError("至少需要开启一个投递范围（持仓/自选/其他）")
    return result


def _normalize_settings(value: Mapping[str, Any]) -> Dict[str, Any]:
    """补齐缺省字段但保留已存值；用于读取历史设置文档。"""
    defaults = default_settings()
    channels_in = value.get("channels") if isinstance(value, Mapping) else None
    channels_in = channels_in if isinstance(channels_in, Mapping) else {}
    for channel in CHANNELS:
        stored = channels_in.get(channel)
        if not isinstance(stored, Mapping):
            continue
        if isinstance(stored.get("enabled"), bool):
            defaults["channels"][channel]["enabled"] = stored["enabled"]
        types = stored.get("types")
        if isinstance(types, Mapping):
            for name, enabled in types.items():
                if name in defaults["channels"][channel]["types"] and isinstance(enabled, bool):
                    defaults["channels"][channel]["types"][name] = enabled
        params = stored.get("params")
        if isinstance(params, Mapping):
            spec = CATALOG[channel]["params"]
            for key, raw in params.items():
                if key not in spec:
                    continue
                try:
                    if spec[key]["type"] == "choice":
                        if raw in spec[key]["choices"]:
                            defaults["channels"][channel]["params"][key] = raw
                    else:
                        defaults["channels"][channel]["params"][key] = _number(
                            spec[key], raw, f"channels.{channel}.params.{key}")
                except SignalSettingsError:
                    # 历史文档里的非法值不回显，保留默认并在下一次保存时纠正
                    continue
    scopes = value.get("scopes") if isinstance(value, Mapping) else None
    if isinstance(scopes, Mapping):
        for scope in SCOPES:
            if isinstance(scopes.get(scope), bool):
                defaults["scopes"][scope] = scopes[scope]
    if value.get("severity_min") in SEVERITIES:
        defaults["severity_min"] = value["severity_min"]
    return defaults


def validate_settings(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """校验一份完整/部分设置；返回合并后的完整设置。"""
    return merge_settings(default_settings(), payload)


def enabled_signal_pairs(settings: Mapping[str, Any]) -> list:
    """返回 ``[(channel, signal_type), ...]``，用于消息流只显示开启的渠道/类型。"""
    pairs = []
    channels = settings.get("channels") or {}
    for channel, spec in channels.items():
        if not isinstance(spec, Mapping) or not spec.get("enabled"):
            continue
        for signal_type, enabled in (spec.get("types") or {}).items():
            if enabled:
                pairs.append((str(channel), str(signal_type)))
    return pairs


def enabled_scopes(settings: Mapping[str, Any]) -> list:
    """返回开启的投递范围（用于消息流过滤）。"""
    scopes = settings.get("scopes") or {}
    return [scope for scope in SCOPES if scopes.get(scope)]
