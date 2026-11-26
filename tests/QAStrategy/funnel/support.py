"""Controlled numerical fixtures; never evidence of real market coverage."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
import os
import numpy as np
import pandas as pd
from run._funnel_packages import load_funnel_packages, component

ROOT = Path(__file__).resolve().parents[3]
_source_override = os.environ.get('QA_FUNNEL_SOURCE_ROOT')
SOURCE = Path(_source_override) if _source_override else ROOT.parent / 'thousand-stock-strategies/backend/src'
if _source_override is not None and (not _source_override.strip() or not SOURCE.is_dir()):
    raise ValueError('QA_FUNNEL_SOURCE_ROOT must name an existing backend/src directory')
PACKAGES = load_funnel_packages()
STRATEGY = PACKAGES['QAStrategy']
INDICATORS = component(PACKAGES, 'QAIndicator', 'indicators')
FEATURES = component(PACKAGES, 'QAIndicator', 'features')
SCORING = component(PACKAGES, 'QAStrategy', 'scoring')
TASKS = component(PACKAGES, 'QAStrategy', 'tasks')
BACKTEST = component(PACKAGES, 'QAStrategy', 'backtest')
STORAGE = component(PACKAGES, 'QASU', 'repository')
WEB = component(PACKAGES, 'QAWebServer', 'handlers')
PARAMETER_MODULE = component(PACKAGES, 'QAStrategy', 'parameters')
CONTRACTS = component(PACKAGES, 'QAStrategy', 'contracts')
Evidence = CONTRACTS.Evidence
FundamentalInput = CONTRACTS.FundamentalInput
FunnelParameters = STRATEGY.FunnelParameters
FunnelScanner = STRATEGY.FunnelScanner
InputUnavailable = CONTRACTS.InputUnavailable
MarketInput = CONTRACTS.MarketInput
ProbabilityInput = CONTRACTS.ProbabilityInput
RunContext = CONTRACTS.RunContext
SectorInput = CONTRACTS.SectorInput
SpecialOverlay = CONTRACTS.SpecialOverlay
StockInput = CONTRACTS.StockInput
PARAMETERS = FunnelParameters.load()
DAY = date(2026, 10, 30)
TZ = ZoneInfo('Asia/Shanghai')
DATES = tuple(d.date() for d in pd.bdate_range(end=str(DAY), periods=220))

def evidence(day=DAY):
    return Evidence('contract_fixture', 'fixture_v1', day, datetime.combine(day, datetime.min.time(), TZ) + timedelta(hours=15, minutes=5))

def context(**changes):
    return replace(RunContext('fixture_run', DAY, datetime(2026, 10, 30, 16, tzinfo=TZ),
                              DATES, 'fixture_universe_v1', Decimal('100000')), **changes)

def market(**changes):
    return replace(MarketInput('early_cycle', 55.0, 3500.0, 3480.0, ('有色金属',),
                               True, 1.0, 500, evidence()), **changes)

def stock(security='SH:600000', **changes):
    steps = np.arange(len(DATES))
    close = 10 + steps * 0.025 + np.sin(steps * 0.65) * 0.12
    frame = pd.DataFrame(dict(date=DATES, security_id=security, open=close - 0.02,
                              high=close + 0.12, low=close - 0.12, close=close,
                              volume=1000000 + steps * 100, amount=500000000.0))
    fin = FundamentalInput(12, 1.2, 'ttm_verified', 'verified', 30, 25, 15, 30,
                           1.2, 3.5, 4.0, 100.0, date(2026, 6, 30), evidence())
    facts = SectorInput(95, 1.2, 1.4, 95, 12, 4, evidence(), evidence())
    model = ProbabilityInput(0.9, 0.9, 'fixture_model', 'fixture_calibrator', PARAMETERS.hash,
                              date(2026, 9, 30), evidence())
    base = StockInput(
        security_id=security, name='合约测试证券', sector='有色金属',
        raw_close=float(close[-1]), raw_previous_close=float(close[-2]), amount_yuan=500000000.0,
        minimum_lot=100, volume_unit='shares', amount_unit='yuan',
        raw_high_limit=float(close[-2] * 1.1), raw_low_limit=float(close[-2] * 0.9),
        is_st=False, suspended=False, listed_date=date(2000, 1, 1), raw_evidence=evidence(),
        qfq_bars=frame, qfq_evidence=evidence(), adjustment_anchor=DAY,
        adjustment_method='fixture_only', sector_input=facts, fundamental=fin,
        probability=model, overlay=SpecialOverlay(False, evidence()),
        industry='有色金属冶炼和压', cycle_sector='有色金属',
    )
    return replace(base, **changes)
