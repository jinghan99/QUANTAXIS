"""策略验收判定规则（策略层）。

把"能否称为可用策略"写成可测函数，避免用叙述代替结论。

判定规则
--------
- 结构层（``layer="structure"``）必须全部 ``pass``，否则结论为
  ``不可用（结构层未通过）``；
- 策略层（``layer="strategy"``）只要出现 ``fail`` / ``blocked`` / ``no_evidence``，
  结论即为 ``不可用（研究态）``；
- 两层都干净才是 ``可用``。

``no_evidence`` 单独存在：证据文件缺失不能当通过，也不会被当成"没做过"的借口。
"""
from __future__ import annotations

from typing import Iterable, Mapping

__all__ = ["VERDICT_USABLE", "VERDICT_RESEARCH_ONLY", "VERDICT_STRUCTURE_BROKEN", "verdict_of"]

VERDICT_USABLE = "可用"
VERDICT_RESEARCH_ONLY = "不可用（研究态）"
VERDICT_STRUCTURE_BROKEN = "不可用（结构层未通过）"


def verdict_of(gates: Iterable[Mapping[str, str]]) -> str:
    """按闸门结果给出结论。

    ``gates`` 每项需含 ``layer`` ∈ {``structure``, ``strategy``} 与 ``verdict``
    ∈ {``pass``, ``fail``, ``blocked``, ``no_evidence``}。
    """
    structure = [g for g in gates if g["layer"] == "structure"]
    strategy = [g for g in gates if g["layer"] == "strategy"]
    if not structure or any(g["verdict"] != "pass" for g in structure):
        return VERDICT_STRUCTURE_BROKEN
    if any(g["verdict"] != "pass" for g in strategy):
        return VERDICT_RESEARCH_ONLY
    return VERDICT_USABLE
