"""Strategy web-adapter registry.

One backend process hosts every strategy's HTTP adapter. Adding a strategy means
adding ``QUANTAXIS/QAWebServer/strategies/<id>.py`` with ``mount(database)`` and
a page under ``frontend/src/views/strategies/<id>/``; no new port or process is
required.

A strategy that fails to mount is reported explicitly and skipped; the backend
keeps serving the other strategies and the cockpit.

``agent`` 是只读研究助手适配器：复用同一挂载与失败隔离机制，但不产出交易信号。
"""
from __future__ import annotations

import importlib
import logging

LOGGER = logging.getLogger(__name__)

STRATEGIES = ('funnel', 'vpa', 'chanvpa', 'dragon', 'agent')
MOUNTED: dict[str, dict] = {}


def mount_strategies(database, **options):
    """Return (routes, closers, statuses) for every registered strategy."""
    routes, closers, statuses = [], [], []
    for strategy_id in STRATEGIES:
        try:
            module = importlib.import_module(f'{__name__}.{strategy_id}')
            mounted = module.mount(database, **options)
        except Exception as exc:  # one strategy must not take down the backend
            LOGGER.exception('Strategy adapter %s failed to mount', strategy_id)
            statuses.append({'id': strategy_id, 'mounted': False,
                             'error': f'{type(exc).__name__}: {exc}'})
            continue
        MOUNTED[strategy_id] = mounted
        routes.extend(mounted['routes'])
        closers.append((strategy_id, mounted['close']))
        statuses.append({'id': strategy_id, 'mounted': True, 'error': None})
    return routes, closers, statuses
