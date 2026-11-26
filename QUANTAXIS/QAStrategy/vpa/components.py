"""Compose real responsibility packages without unrelated application bootstrap.

The normal application uses canonical imports. The explicit isolated research
entry loads the same real packages under distinct names, as the project's
isolated funnel entry does. Existing application modules are never replaced.
"""
from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]
OWNERS = frozenset(("QAData", "QAIndicator", "QAFetch", "QASU", "QIFI", "QAMarket", "QAWebServer"))


def base_component(owner: str, module: str) -> ModuleType:
    """Load a project-wide module (not a VPA subpackage) without bootstrapping QUANTAXIS."""
    if owner not in OWNERS or not module.isidentifier():
        raise ValueError("Unknown base component")
    if __package__.startswith("QUANTAXIS."):
        return importlib.import_module(f"QUANTAXIS.{owner}.{module}")
    path = ROOT / "QUANTAXIS" / owner / f"{module}.py"
    name = "_qa_base_" + owner.lower() + "_" + module
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot compose {owner}.{module}")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    try:
        spec.loader.exec_module(loaded)
    except BaseException:
        del sys.modules[name]
        raise
    return loaded


def component(owner: str, module: str) -> ModuleType:
    if owner not in OWNERS or not module.isidentifier():
        raise ValueError("Unknown VPA component")
    if __package__.startswith("QUANTAXIS."):
        return importlib.import_module(f"QUANTAXIS.{owner}.vpa.{module}")
    path = ROOT / "QUANTAXIS" / owner / "vpa" / "__init__.py"
    name = "_qa_vpa_" + owner.lower()
    if name in sys.modules:
        package = sys.modules[name]
        if Path(package.__file__).resolve() != path.resolve():
            raise RuntimeError("VPA package name already belongs to a different file")
    else:
        spec = importlib.util.spec_from_file_location(name, path,
                                                     submodule_search_locations=[str(path.parent)])
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot compose {owner}.vpa")
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        try:
            spec.loader.exec_module(package)
        except BaseException:
            del sys.modules[name]
            raise
    return importlib.import_module(f"{name}.{module}")
