"""Scheduled funnel data jobs: board, benchmark and financial.

Each job composes the formal QAFetch source and QASU persistence layer. It
writes run receipts through the existing repositories and returns a small
status dict; it never touches shared bars or starts a web service.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import logging

LOGGER = logging.getLogger(__name__)
SHANGHAI_OFFSET = timedelta(hours=8)


def _today() -> date:
    return (datetime.utcnow() + SHANGHAI_OFFSET).date()


def _database():
    from QUANTAXIS.QAUtil.QASetting import QASETTING
    return QASETTING.client.quantaxis


def collect_board_data_job() -> dict:
    try:
        from QUANTAXIS.QAFetch.funnel.board_data import collect_board_data
        from QUANTAXIS.QASU.funnel.board_data import BoardDataRepository
        from QUANTAXIS.QASU.funnel.board_flow import BoardFlowRepository
        flow_rows, definitions, memberships = collect_board_data(
            source='sina', board_types=('industry', 'concept'),
            limit=300, limit_per_board=10000)
        as_of_dates = {row.as_of_date for row in memberships}
        if len(as_of_dates) != 1:
            raise ValueError(f'mixed board membership dates: {sorted(as_of_dates)}')
        as_of_date = next(iter(as_of_dates))
        database = _database()
        board_repo = BoardDataRepository(database)
        board_repo.initialize()
        receipt = board_repo.save(
            definitions, memberships, source='sina', as_of_date=as_of_date,
            observed_at=definitions[0].observed_at, source_quality='ok')
        flow_repo = BoardFlowRepository(database)
        flow_repo.initialize()
        flow_receipt = flow_repo.save(
            flow_rows, source='sina', observed_at=definitions[0].observed_at,
            source_quality=('partial' if any(row.trade_date is None for row in flow_rows)
                            else 'ok'))
        LOGGER.info('Board data job completed as_of=%s boards=%s members=%s flow=%s',
                    as_of_date, receipt['definition_count'],
                    receipt['membership_count'], flow_receipt['saved_count'])
        return {'status': 'completed', 'as_of_date': as_of_date,
                'run_id': receipt['_id'], 'definitions': receipt['definition_count'],
                'memberships': receipt['membership_count'],
                'flow_run_id': flow_receipt['_id'],
                'flow_saved': flow_receipt['saved_count']}
    except Exception as exc:
        LOGGER.exception('Board data job failed')
        return {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}


def collect_benchmark_job(as_of_date: date | None = None) -> dict:
    try:
        from QUANTAXIS.QAFetch.funnel.benchmark import collect_benchmark
        from QUANTAXIS.QASU.funnel.benchmark import BenchmarkRepository
        end = as_of_date or _today()
        start = end - timedelta(days=420)
        bars = collect_benchmark('tencent:sh_comp', start=start, end=end)
        repo = BenchmarkRepository(_database())
        repo.initialize()
        receipt = repo.save(bars, source='tencent', observed_at=bars[0].observed_at)
        LOGGER.info('Benchmark job completed end=%s bars=%s', end,
                    receipt['saved_count'])
        return {'status': 'completed', 'end_date': end.isoformat(),
                'run_id': receipt['_id'], 'saved': receipt['saved_count'],
                'last': bars[-1].bar_time}
    except Exception as exc:
        LOGGER.exception('Benchmark job failed')
        return {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}


def collect_financial_job() -> dict:
    try:
        from QUANTAXIS.QAFetch.funnel.financial import collect_financial_reports
        from QUANTAXIS.QASU.funnel.financial import FinancialRepository
        root = Path(__file__).resolve().parents[3] / 'samples/financial/tdx'
        reports, files = collect_financial_reports(count=8, cache_dir=root)
        repo = FinancialRepository(_database())
        repo.initialize()
        receipt = repo.save(reports, source='tdx',
                            observed_at=reports[0].observed_at)
        LOGGER.info('Financial job completed reports=%s dates=%s',
                    receipt['saved_count'], receipt['report_dates'])
        return {'status': 'completed', 'run_id': receipt['_id'],
                'saved': receipt['saved_count'],
                'report_dates': receipt['report_dates'],
                'files': [item['name'] for item in files]}
    except Exception as exc:
        LOGGER.exception('Financial job failed')
        return {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
