"""缠论实现参数（口径 v0.2）。

对应文档
--------
- ``doc/chan/01-spec-v0.1.md`` §13.1 裁定基线、C-12.1 ``params_hash``
- ``doc/chan/03-decisions.md`` Q1–Q10

本模块只做参数定义与校验，不做任何计算。任何口径改动都必须改变
``params_hash``，否则新旧结果会被混用。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Dict, Tuple

__all__ = ["ChanParams", "DEFAULT_PARAMS", "DECLARED_ONLY_FIELDS"]


_BI_MODES = ("old", "new")
_XD_MODES = ("feature_seq",)
_ZS_BASES = ("xd_priority_bi_fallback", "xd", "bi")
_ZS_MODES = ("first2_z", "first3")
_BC_BASES = ("c_vs_b", "c_vs_a", "both")
_FORCE_MODES = ("macd_area", "ma_area", "structure")
_ADJ_MODES = ("qfq", "hfq", "none")
_FX_MODES = ("rule_first_weighted_secondary", "rule_only", "weighted_only")
_B2_POSITIONS = ("any", "below_zs", "inside_zs", "above_zs")
_SUSPEND_MODES = ("exclude_and_recompute", "hold")
_MIN_LEVELS = ("1m", "5m", "15m", "30m", "60m", "D", "W", "M")
_UPGRADE_BY = ("overlap", "count9")
_CONFIRM_MODES = ("breakout", "segment")

#: 仅「标称」、当前代码未读取的字段（Wave 6：effective 哈希会排除它们）。
#: 依据：全仓 grep 无任何属性读取（``params.X`` / ``.X``）。新增字段默认视为
#: 参与计算；只有确认代码完全不读取时才可加入此集合，否则会让真实行为变化
#: 不改变哈希。字段一旦被接入计算，必须同时从这里移除。
DECLARED_ONLY_FIELDS: frozenset = frozenset({
    "force_mode",
    "adj_mode",
    "fx_strength_mode",
    "b2_position",
    "suspend_mode",
    "z_n_max",
    "bc_invalidate_n",
    "pivot_overlap_strict",
    "ma_pairs",
    "signal_weights",
})

#: 兼容旧名（外部可能已引用）
DISPLAY_ONLY_FIELDS = DECLARED_ONLY_FIELDS


@dataclass(frozen=True)
class ChanParams:
    """缠论口径参数。

    字段顺序与 ``doc/chan/01-spec-v0.1.md`` C-12.1 的 ``params_hash`` 字段清单
    一一对应，新增字段必须同步更新文档与测试。
    """

    # --- 结构口径 ---
    bi_mode: str = "old"
    xd_mode: str = "feature_seq"
    zs_basis: str = "xd_priority_bi_fallback"
    zs_mode: str = "first2_z"
    bc_basis: str = "both"
    force_mode: str = "macd_area"
    estimate_x2: bool = True
    adj_mode: str = "qfq"
    fx_strength_mode: str = "rule_first_weighted_secondary"
    b2_position: str = "any"
    suspend_mode: str = "exclude_and_recompute"
    min_level: str = "1m"
    upgrade_by: str = "overlap"
    confirm_mode: str = "breakout"  # breakout / segment（信号可知时间口径）

    # --- 数值阈值 ---
    z_n_max: int = 9
    bc_invalidate_n: int = 20
    pivot_overlap_strict: bool = True
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    min_bi_len: int = 7
    # --- B3 级别闸门（默认关闭；开启后影响 B1/S1 输出与 params_hash）---
    b1_level_gate: bool = False
    b1_min_zs: int = 2
    #: B1 判定口径：loose=现状；strict=趋势前置，不满足归为 P1 盘整背驰
    b1_mode: str = "loose"
    #: 交易信号预热：前 N 根只做结构，不输出信号（0=关闭）
    warmup_bars: int = 120
    #: 结构止损缓冲（ATR 倍数）；0 表示使用极值本身
    invalidate_atr_buffer: float = 0.5
    #: 同一中枢+方向只保留一个背驰信号
    b1_dedup: bool = True
    #: 单中枢背驰统一标记为 P1/P1S（不叫 B1/S1）
    b1_weak_as_p1: bool = True
    #: 二买必须依赖一买且回调低点高于一买低点
    b2_parent_check: bool = True
    #: 信号有效期（根数）；确认后超过 N 根未失效即标记 expired（0=不过期）
    signal_ttl_bars: int = 60

    # --- 权重 ---
    ma_pairs: Tuple[Tuple[int, int], ...] = ((5, 10),)
    fx_weights: Tuple[float, float, float, float, float] = (0.20, 0.25, 0.25, 0.15, 0.15)
    signal_weights: Tuple[float, float, float, float] = (0.40, 0.30, 0.20, 0.10)

    # ------------------------------------------------------------------
    def validate(self) -> None:
        """校验参数取值，非法时抛 ``ValueError``。"""
        checks = (
            ("bi_mode", self.bi_mode, _BI_MODES),
            ("xd_mode", self.xd_mode, _XD_MODES),
            ("zs_basis", self.zs_basis, _ZS_BASES),
            ("zs_mode", self.zs_mode, _ZS_MODES),
            ("bc_basis", self.bc_basis, _BC_BASES),
            ("force_mode", self.force_mode, _FORCE_MODES),
            ("adj_mode", self.adj_mode, _ADJ_MODES),
            ("fx_strength_mode", self.fx_strength_mode, _FX_MODES),
            ("b2_position", self.b2_position, _B2_POSITIONS),
            ("suspend_mode", self.suspend_mode, _SUSPEND_MODES),
            ("min_level", self.min_level, _MIN_LEVELS),
            ("upgrade_by", self.upgrade_by, _UPGRADE_BY),
            ("confirm_mode", self.confirm_mode, _CONFIRM_MODES),
        )
        for name, value, allowed in checks:
            if value not in allowed:
                raise ValueError(f"{name}={value!r} 非法，可选值：{allowed}")

        if type(self.warmup_bars) is not int or self.warmup_bars < 0:
            raise ValueError("warmup_bars 必须为非负整数")
        if type(self.invalidate_atr_buffer) not in (int, float) or self.invalidate_atr_buffer < 0:
            raise ValueError("invalidate_atr_buffer 必须为非负数")
        if type(self.signal_ttl_bars) is not int or self.signal_ttl_bars < 0:
            raise ValueError("signal_ttl_bars 必须为非负整数")
        if self.z_n_max < 3:
            raise ValueError("z_n_max 必须 >= 3")
        if self.bc_invalidate_n < 1:
            raise ValueError("bc_invalidate_n 必须 >= 1")
        if self.min_bi_len < 5:
            raise ValueError("min_bi_len 必须 >= 5")
        if not (0 <= self.b1_min_zs <= 9):
            raise ValueError("b1_min_zs 需在 0~9")
        if self.b1_mode not in ("loose", "strict"):
            raise ValueError("b1_mode 可选：('loose', 'strict')")
        if not (0 < self.macd_fast < self.macd_slow):
            raise ValueError("MACD 参数必须满足 0 < fast < slow")
        if abs(sum(self.fx_weights) - 1.0) > 1e-6:
            raise ValueError("fx_weights 之和必须为 1")
        if abs(sum(self.signal_weights) - 1.0) > 1e-6:
            raise ValueError("signal_weights 之和必须为 1")

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, object]:
        """转为可序列化字典（tuple 保持 tuple，便于稳定哈希）。"""
        return asdict(self)

    def canonical_json(self, scope: str = "declared") -> str:
        """生成用于哈希的规范 JSON（键排序、紧凑分隔符）。"""
        raw = self.to_dict()
        if scope == "effective":
            raw = {k: v for k, v in raw.items() if k not in DECLARED_ONLY_FIELDS}
        # asdict 会把 tuple 变成 tuple，json 能直接序列化为数组；
        # 浮点统一保留 6 位，避免 0.1 与 0.10000000000000001 产生不同哈希。
        normalized = _normalize(raw)
        return json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def params_hash(self, scope: str = "effective") -> str:
        """返回 16 位十六进制口径哈希，对应 C-12.1。

        - ``scope="effective"``（**默认**，2026-11-15 起）：只哈希真正参与计算的
          字段，排除 ``DECLARED_ONLY_FIELDS``；代码行为变化才改变哈希；
        - ``scope="declared"``：对全部字段哈希，保留旧口径，可用于历史对照。

        ⚠️ 切换默认已由用户确认，历史 uid 与旧报告不再直接可比；旧值见
        ``doc/chan/06-code-plan.md`` 的迁移说明。
        """
        if scope not in ("declared", "effective"):
            raise ValueError("scope 可选：('declared', 'effective')")
        payload = self.canonical_json(scope=scope)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def effective_hash(self) -> str:
        """只含参与计算字段的哈希（等同 ``params_hash()`` 默认口径）。"""
        return self.params_hash("effective")

    def declared_hash(self) -> str:
        """全部字段的哈希（旧口径，供历史对照）。"""
        return self.params_hash("declared")

    def replace(self, **kwargs) -> "ChanParams":
        """返回替换若干字段后的新参数对象。"""
        data = self.to_dict()
        data.update(kwargs)
        return ChanParams(**data)


def _normalize(value):
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    return value


DEFAULT_PARAMS = ChanParams()
DEFAULT_PARAMS.validate()
