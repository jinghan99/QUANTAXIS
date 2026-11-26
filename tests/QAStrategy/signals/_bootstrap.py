"""信号测试引导。

``QUANTAXIS/__init__.py`` 在导入时会连接 MongoDB（本项目已知副作用），因此安装
“只带 ``__path__`` 的包壳”，让子包按真实全名导入而不执行顶层或策略包的
``__init__``（策略包会间接加载 QAData/QAUtil，触发数据库连接）。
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
    ("QUANTAXIS.QAStrategy.chan", "QUANTAXIS/QAStrategy/chan"),
    ("QUANTAXIS.QAStrategy.vpa", "QUANTAXIS/QAStrategy/vpa"),
    ("QUANTAXIS.QAStrategy.funnel", "QUANTAXIS/QAStrategy/funnel"),
):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg
