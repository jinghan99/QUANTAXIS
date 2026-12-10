"""QAAgent 测试引导：避免导入 QUANTAXIS 顶层包触发 MongoDB 连接。"""

from __future__ import annotations

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[2]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAAgent", "QUANTAXIS/QAAgent"),
    ("QUANTAXIS.QASU", "QUANTAXIS/QASU"),
    ("QUANTAXIS.QAWebServer", "QUANTAXIS/QAWebServer"),
):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

import QUANTAXIS.QAAgent  # noqa: E402,F401
