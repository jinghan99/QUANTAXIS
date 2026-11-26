"""QASU 测试引导（只带 __path__ 的包壳，避免导入 QUANTAXIS 顶层触发 MongoDB 连接）。"""
from __future__ import annotations

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[3]

for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QASU", "QUANTAXIS/QASU"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg
