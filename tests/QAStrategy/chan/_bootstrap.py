"""策略层测试引导。

``QUANTAXIS/__init__.py`` 在导入时会连接 MongoDB（本项目已知副作用），
因此这里安装“只带 __path__ 的包壳”，让子包按真实全名导入而不执行顶层
``__init__``。
"""
from __future__ import annotations

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[3]

for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

import QUANTAXIS.QAIndicator.chan as chan  # noqa: E402,F401
import QUANTAXIS.QAStrategy.chan as strat  # noqa: E402,F401
