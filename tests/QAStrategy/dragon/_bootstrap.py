"""Dragon tests bootstrap: package shells avoid the top-level MongoDB side effect."""
from __future__ import annotations

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAData", "QUANTAXIS/QAData"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QASU", "QUANTAXIS/QASU"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
    ("QUANTAXIS.QAWebServer", "QUANTAXIS/QAWebServer"),
):
    if _name not in sys.modules:
        package = types.ModuleType(_name)
        package.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = package

import QUANTAXIS.QAStrategy.dragon as dragon  # noqa: E402,F401
