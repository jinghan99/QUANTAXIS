"""信号端点测试引导：只装包壳，避免 ``QAWebServer.__init__`` 触发 QIFI/Mongo 连接。"""
from __future__ import annotations

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAWebServer", "QUANTAXIS/QAWebServer"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
    ("QUANTAXIS.QAStrategy.chan", "QUANTAXIS/QAStrategy/chan"),
    ("QUANTAXIS.QAStrategy.vpa", "QUANTAXIS/QAStrategy/vpa"),
    ("QUANTAXIS.QAStrategy.funnel", "QUANTAXIS/QAStrategy/funnel"),
    ("QUANTAXIS.QAStrategy.signals", "QUANTAXIS/QAStrategy/signals"),
    ("QUANTAXIS.QASU", "QUANTAXIS/QASU"),
):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg
