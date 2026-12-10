"""Funnel strategy HTTP adapter mounted into the main backend.

The funnel manager is constructed once at backend startup and closed on
shutdown. Mounting initializes the two research-run indexes and the model
registry (idempotent), recovers runs left by a previous process and starts the
liveness watchdog; it never writes market data.
"""
from __future__ import annotations

import logging

from QUANTAXIS.QAFetch.funnel import market_view
from QUANTAXIS.QAFetch.funnel.model import ModelArtifactSource
from QUANTAXIS.QAFetch.funnel.outcomes import OutcomeSource
from QUANTAXIS.QAFetch.funnel.pit import PitAuditor
from QUANTAXIS.QAIndicator.funnel import indicators
from QUANTAXIS.QAIndicator.funnel.features import feature_frame
from QUANTAXIS.QASU.daily_schedule import attach_funnel_scan_manager, attach_paper_service
from QUANTAXIS.QASU.desk.account_repository import AccountRepository
from QUANTAXIS.QASU.funnel.backtest_repository import BacktestRepository
from QUANTAXIS.QASU.funnel.paper_positions import FunnelPaperPositions
from QUANTAXIS.QASU.funnel.model_registry import ModelRegistry
from QUANTAXIS.QASU.funnel.pit_repository import PitAuditRepository
from QUANTAXIS.QASU.funnel.repository import ScanRepository
from QUANTAXIS.QAStrategy.funnel import FunnelParameters, FunnelScanner
from QUANTAXIS.QAStrategy.funnel.backtest import ForwardOutcomeRunner, summarize
from QUANTAXIS.QAStrategy.funnel.live_inputs import MongoLiveFunnelInputs
from QUANTAXIS.QAStrategy.funnel.tasks import FunnelTaskManager
from QUANTAXIS.QAWebServer.funnel.handlers import funnel_routes

LOGGER = logging.getLogger(__name__)

def mount(database, parameters_path=None, profile_mode='computed', limit=6000, **_options):
    repository = ScanRepository(database)
    repository.initialize()
    registry = ModelRegistry(database)
    registry.initialize()
    registry.ensure_default()
    active_manifest = registry.active_manifest_path()
    inputs = MongoLiveFunnelInputs(
        database, model_source=ModelArtifactSource(active_manifest),
        feature_builder=feature_frame, board_flow_source='sina',
        universe_limit=limit)
    scanner = FunnelScanner(
        FunnelParameters.load(parameters_path) if parameters_path else FunnelParameters.load(),
        indicators=indicators, profile_mode=profile_mode)
    manager = FunnelTaskManager(repository, inputs, scanner.parameters, scanner=scanner)
    manager.registry = registry
    manager.model_source_factory = lambda path: ModelArtifactSource(path)
    manager.active_manifest = active_manifest
    manager.market_view = market_view
    backtest_repository = BacktestRepository(database)
    backtest_repository.initialize()
    manager.backtest_repository = backtest_repository
    manager.backtest_source = OutcomeSource(database)
    manager.backtest_summarize = summarize
    manager.backtest_runner_factory = ForwardOutcomeRunner
    pit_repository = PitAuditRepository(database)
    pit_repository.initialize()
    manager.pit_repository = pit_repository
    manager.pit_auditor = PitAuditor(database)
    from QUANTAXIS.QAUtil.runtime_env import current_environment
    accounts = AccountRepository(database, database.client.QAREALTIME,
                                 environment=current_environment())
    paper_positions = FunnelPaperPositions(database, accounts)
    paper_positions.initialize()
    paper_positions.ensure_account()
    manager.accounts = accounts
    manager.paper_positions = paper_positions
    attach_paper_service(paper_positions)
    attach_funnel_scan_manager(manager)
    manager.recover_orphans()
    manager.start()
    LOGGER.info('Funnel strategy mounted into the main backend')
    return {'routes': funnel_routes(manager), 'close': manager.close}
