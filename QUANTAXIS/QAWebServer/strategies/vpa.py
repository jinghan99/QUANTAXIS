"""VPA strategy HTTP adapter mounted into the main backend.

Index initialisation is idempotent and only touches VPA research, discovery and
daily-scan collections; market data stays read-only. The service and scanner
are closed on shutdown.
"""
from __future__ import annotations

import logging
import socket

from QUANTAXIS.QAFetch.trading_calendar import MongoTradingCalendar
from QUANTAXIS.QAFetch.vpa.inputs import MongoVPAInputs
from QUANTAXIS.QASU.vpa.discovery import DiscoveryRepository
from QUANTAXIS.QASU.vpa.repository import ResearchRepository
from QUANTAXIS.QASU.vpa.scan_repository import ScanRepository
from QUANTAXIS.QAStrategy.vpa import VPAParameters, contracts
from QUANTAXIS.QAStrategy.vpa.scanner import DailyVpaScanner
from QUANTAXIS.QAStrategy.vpa.service import ResearchService
from QUANTAXIS.QAWebServer.vpa.handlers import vpa_routes

LOGGER = logging.getLogger(__name__)


def mount(database, **_options):
    parameters = VPAParameters.load()
    repository = ResearchRepository(database)
    repository.initialize()
    discovery = DiscoveryRepository(database)
    discovery.initialize()
    inputs = MongoVPAInputs(database, contracts, calendar=MongoTradingCalendar(database))
    service = ResearchService(inputs, repository, parameters,
                              owner_host=socket.gethostname())
    scan_repository = ScanRepository(database)
    scan_repository.initialize()
    scanner = DailyVpaScanner(inputs, scan_repository, parameters,
                              code_version=service.code_version,
                              owner_host=socket.gethostname())
    LOGGER.info('VPA strategy mounted into the main backend')

    def close():
        scanner.close()
        service.close()

    return {'routes': vpa_routes(service, discovery, scanner),
            'close': close, 'scanner': scanner,
            'service': service, 'scan_repository': scan_repository}
