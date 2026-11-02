"""Explicit composition of real strategy subpackages for the isolated dev entry.

QUANTAXIS parent imports initialize unrelated application components. This loader
loads the actual child packages under distinct names, so identically named funnel
packages cannot shadow one another. It does not create fake parent modules or
replace already-imported application modules. Normal application imports keep
their canonical QUANTAXIS.<owner>.funnel paths.
"""
from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
OWNERS = ('QAFetch', 'QAData', 'QAIndicator', 'QAStrategy', 'QASU', 'QAWebServer')


def load_funnel_packages(owners: tuple[str, ...] = OWNERS) -> dict[str, ModuleType]:
    packages = {}
    for owner in owners:
        if owner not in OWNERS:
            raise ValueError('Unsupported funnel package owner: ' + owner)
        path = ROOT / 'QUANTAXIS' / owner / 'funnel' / '__init__.py'
        name = '_qa_funnel_' + owner.lower()
        if name in sys.modules:
            package = sys.modules[name]
            if Path(package.__file__).resolve() != path.resolve():
                raise RuntimeError('Funnel package name is already bound to a different path')
        else:
            spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)])
            if spec is None or spec.loader is None:
                raise ImportError('Cannot load funnel package: ' + str(path))
            package = importlib.util.module_from_spec(spec)
            sys.modules[name] = package
            try:
                spec.loader.exec_module(package)
            except BaseException:
                del sys.modules[name]
                raise
        packages[owner] = package
    return packages


def component(packages: dict[str, ModuleType], owner: str, module: str) -> ModuleType:
    return importlib.import_module(packages[owner].__name__ + '.' + module)
