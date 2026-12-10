"""Dragon strategy HTTP adapter mounted into the main backend.

Mounting initializes only the three ``dragon_scan_*`` indexes. Market data stays
read-only. The adapter is dev-bound through the existing registry and never
places an order or creates a trading account.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource
from QUANTAXIS.QASU.dragon.repository import DragonRepository
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner
from QUANTAXIS.QAWebServer.dragon.handlers import dragon_routes

LOGGER = logging.getLogger(__name__)


def mount(database, **_options):
    from QUANTAXIS.QAUtil.runtime_env import current_environment

    environment = current_environment()
    parameters = DragonParameters.load()
    repository = DragonRepository(database, environment=environment)
    repository.initialize()
    source = DragonInputSource(database, environment=environment)
    scanner = DragonScanner(source, repository, parameters)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-dragon")
    LOGGER.info("Dragon strategy mounted into the main backend (read-only)")

    def close() -> None:
        executor.shutdown(wait=False, cancel_futures=True)

    return {
        "routes": dragon_routes(database, source, repository, parameters, scanner, executor),
        "close": close,
        "scanner": scanner,
        "source": source,
        "repository": repository,
        "parameters": parameters,
    }
