"""ChanVPA 评分参数（口径 v1）与稳定哈希。

职责边界（``AGENTS.md`` 第 4.1 节）：本模块只做**参数定义与校验**，
不做取数、不做结构计算、不做评分、不写数据库。

口径声明
--------
- 本文件的数值分两类：需求给定的门槛（80 分、RR 2.0、三套权重表）与
  **工程假设值**（归一化窗口、缩量分档、回撤分档等），后者未经过市场验证；
- 任何数值变动都必须改动 ``version``，否则新旧结果会被混用；
- ``params_hash`` 对全部字段做规范 JSON 哈希，浮点统一保留 6 位，
  避免 ``0.1`` 与 ``0.10000000000000001`` 产生不同哈希。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace as dataclass_replace
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from typing import Any, Mapping

__all__ = [
    "B1_SUB_ITEMS",
    "B2_SUB_ITEMS",
    "B3_SUB_ITEMS",
    "ChanVpaParams",
    "DEFAULT_PATH",
]

#: B1 子项顺序，与 ``parameters_v1.json`` 的 ``b1_weights`` 一一对应。
B1_SUB_ITEMS = (
    "chan_divergence",
    "decline_efficiency",
    "decline_volume_decay",
    "low_zone_absorption",
    "rebound_demand",
    "higher_timeframe",
    "risk_reward",
)
#: B2 子项顺序。
B2_SUB_ITEMS = (
    "chan_b2_structure",
    "prior_advance_quality",
    "pullback_volume_contraction",
    "pullback_depth",
    "pullback_supply_weakening",
    "demand_return",
    "higher_timeframe",
    "risk_reward",
)
#: B3 子项顺序。
B3_SUB_ITEMS = (
    "chan_zone_structure",
    "valid_breakout",
    "breakout_volume_quality",
    "breakout_close_location",
    "pullback_volume_contraction",
    "pullback_no_reentry",
    "secondary_demand",
    "risk_reward",
)

DEFAULT_PATH = Path(__file__).with_name("parameters_v1.json")

_INTEGER_FIELDS = (
    "minimum_bars",
    "maximum_bars",
    "analysis_window_days",
    "normalization_window",
    "atr_window",
    "weekly_ma_period",
    "position_lookback",
)


@dataclass(frozen=True)
class ChanVpaParams:
    """ChanVPA 的完整、显式参数集合（不允许缺省字段参与哈希）。"""

    # --- 版本与窗口 ---
    version: str
    minimum_bars: int
    maximum_bars: int
    #: 单股分析的默认回看长度（自然日），终点为最新完整交易日。
    #: 730 天约等于 485 根日线；界面必须展示该值并允许调整。
    analysis_window_days: int
    normalization_window: int
    atr_window: int

    # --- VPA 单根阈值（沿用 VPA 量价口径，不另造一套）---
    volume_high_ratio: float
    volume_ultra_ratio: float
    volume_low_ratio: float
    demand_volume_ratio: float
    close_high_location: float
    close_low_location: float
    body_directional_fraction: float
    body_small_fraction: float
    relative_body_narrow: float
    wide_spread_ratio: float
    long_wick_fraction: float

    # --- 笔/段级分档（本策略新增）---
    pullback_volume_strong: float
    pullback_volume_mild: float
    pullback_volume_neutral: float
    retrace_shallow: float
    retrace_normal: float
    retrace_deep: float
    down_decay_threshold: float
    body_shrink_threshold: float

    # --- 大周期趋势环境 ---
    weekly_ma_period: int
    position_lookback: int
    b1_position_max: float

    # --- 风险与等级 ---
    minimum_rr: float
    atr_stop_multiplier: float
    score_s: float
    score_a: float
    score_b: float
    score_c: float
    minimum_completeness: float

    # --- 三套权重表（各 100 分）---
    b1_weights: tuple[int, ...]
    b2_weights: tuple[int, ...]
    b3_weights: tuple[int, ...]

    # ------------------------------------------------------------------
    def validate(self) -> None:
        """校验取值与分档顺序，非法时抛 ``ValueError``。"""
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("version 必须为非空文本")

        for name in _INTEGER_FIELDS:
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} 必须为正整数")

        if not 120 <= self.minimum_bars <= self.maximum_bars <= 2000:
            raise ValueError("必须满足 120 <= minimum_bars <= maximum_bars <= 2000")
        if self.analysis_window_days < self.minimum_bars:
            raise ValueError(
                "analysis_window_days 必须 >= minimum_bars（自然日回看需覆盖最少根数）"
            )
        if self.analysis_window_days > 3650:
            raise ValueError("analysis_window_days 不得超过 3650（十年），避免无界历史回看")
        if self.minimum_bars < self.normalization_window + 2:
            raise ValueError("minimum_bars 必须 >= normalization_window + 2")
        if self.minimum_bars < self.atr_window + 2:
            raise ValueError("minimum_bars 必须 >= atr_window + 2")

        for name in _ratio_fields():
            value = getattr(self, name)
            if type(value) not in (int, float) or not isfinite(value) or value <= 0:
                raise ValueError(f"{name} 必须为有限正数")

        if not self.volume_low_ratio < 1 < self.volume_high_ratio < self.volume_ultra_ratio:
            raise ValueError("量能分档必须满足 volume_low < 1 < high < ultra")
        if not 1 <= self.demand_volume_ratio < self.volume_ultra_ratio:
            raise ValueError("demand_volume_ratio 需在 [1, volume_ultra_ratio) 内")
        if not 0 < self.close_low_location < 0.5 < self.close_high_location < 1:
            raise ValueError("收盘位置分档必须满足 0 < 低 < 0.5 < 高 < 1")
        if not 0 < self.body_small_fraction < self.body_directional_fraction <= 1:
            raise ValueError("实体分档必须满足 0 < small < directional <= 1")
        if not 0 < self.relative_body_narrow < 1:
            raise ValueError("relative_body_narrow 需在 (0, 1) 内")
        if not self.wide_spread_ratio > 1:
            raise ValueError("wide_spread_ratio 必须 > 1")
        if not 0 < self.long_wick_fraction < 1:
            raise ValueError("long_wick_fraction 需在 (0, 1) 内")
        if not 0 < self.pullback_volume_strong < self.pullback_volume_mild \
                < self.pullback_volume_neutral < 1:
            raise ValueError("回调量比分档必须严格递增且 < 1")
        if not 0 < self.retrace_shallow < self.retrace_normal < self.retrace_deep < 1:
            raise ValueError("回撤分档必须严格递增且 < 1")
        if not 0 < self.down_decay_threshold < 1:
            raise ValueError("down_decay_threshold 需在 (0, 1) 内")
        if not 0 < self.body_shrink_threshold < 1:
            raise ValueError("body_shrink_threshold 需在 (0, 1) 内")
        if not 0 < self.b1_position_max < 1:
            raise ValueError("b1_position_max 需在 (0, 1) 内")
        if not 1 <= self.minimum_rr <= 10:
            raise ValueError("minimum_rr 需在 [1, 10] 内")
        if not 0 <= self.atr_stop_multiplier <= 3:
            raise ValueError("atr_stop_multiplier 需在 [0, 3] 内")
        if not 0 < self.score_c < self.score_b < self.score_a < self.score_s <= 100:
            raise ValueError("等级门槛必须满足 0 < C < B < A < S <= 100")
        if not 0 < self.minimum_completeness <= 1:
            raise ValueError("minimum_completeness 需在 (0, 1] 内")

        for name, items in (("b1_weights", B1_SUB_ITEMS),
                            ("b2_weights", B2_SUB_ITEMS),
                            ("b3_weights", B3_SUB_ITEMS)):
            weights = getattr(self, name)
            if not isinstance(weights, tuple) or len(weights) != len(items):
                raise ValueError(f"{name} 必须为长度 {len(items)} 的元组")
            if any(type(weight) is not int or weight <= 0 for weight in weights):
                raise ValueError(f"{name} 的每个分值必须为正整数")
            if sum(weights) != 100:
                raise ValueError(f"{name} 之和必须为 100，实际 {sum(weights)}")

    # ------------------------------------------------------------------
    @property
    def snapshot(self) -> dict[str, Any]:
        """可 JSON 序列化的完整快照（元组转列表）。"""
        payload = asdict(self)
        for name in ("b1_weights", "b2_weights", "b3_weights"):
            payload[name] = list(payload[name])
        return payload

    def canonical_json(self) -> str:
        """规范 JSON：键排序、紧凑分隔、浮点 6 位。"""
        return json.dumps(
            _normalize(self.snapshot),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )

    def params_hash(self) -> str:
        """16 位十六进制口径哈希。"""
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()[:16]

    @property
    def hash(self) -> str:
        """``params_hash()`` 的属性别名。"""
        return self.params_hash()

    def replace(self, **changes: Any) -> "ChanVpaParams":
        """返回替换若干字段后的新参数对象（不修改原对象）。"""
        return dataclass_replace(self, **changes)

    # ------------------------------------------------------------------
    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> "ChanVpaParams":
        """从映射构造；拒绝缺字段与未知字段，避免隐式默认值。"""
        if not isinstance(payload, Mapping):
            raise ValueError("参数快照必须为映射")
        expected = {item.name for item in fields(cls)}
        actual = set(payload)
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        if missing:
            raise ValueError(f"参数缺字段：{missing}")
        if unknown:
            raise ValueError(f"参数含未知字段：{unknown}")
        values = dict(payload)
        for name in ("b1_weights", "b2_weights", "b3_weights"):
            value = values[name]
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"{name} 必须为序列")
            values[name] = tuple(value)
        params = cls(**values)
        params.validate()
        return params

    @classmethod
    def load(cls, path: Path | None = None) -> "ChanVpaParams":
        """读取版本化 JSON 快照（默认 ``parameters_v1.json``）。"""
        snapshot = path if path is not None else DEFAULT_PATH
        return cls.from_mapping(json.loads(Path(snapshot).read_text(encoding="utf-8")))


def _ratio_fields() -> tuple[str, ...]:
    """所有“有限正数”字段（整数字段与权重表除外）。"""
    excluded = set(_INTEGER_FIELDS) | {
        "version", "b1_weights", "b2_weights", "b3_weights",
        "atr_stop_multiplier",
    }
    return tuple(item.name for item in fields(ChanVpaParams) if item.name not in excluded)


def _normalize(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    return value
