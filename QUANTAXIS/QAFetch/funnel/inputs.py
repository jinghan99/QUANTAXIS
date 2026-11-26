"""Bounded read-only funnel data preflight. No imports of the QA application.

Collection existence/counts are evidence of storage only, never factor readiness.
Current TDX collection documents are inspected without rewriting their schema.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo


class MongoFunnelInputs:
    def __init__(self, database: Any, *, model_source: Any = None, normalizer: Any = None):
        if database.name != 'quantaxis':
            raise ValueError('funnel data must use configured quantaxis database')
        self.database = database
        if model_source is None:
            from .model import ModelArtifactSource
            model_source = ModelArtifactSource()
        if normalizer is None:
            from QUANTAXIS.QAData.funnel.normalize import canonical_qfq_window
            normalizer = canonical_qfq_window
        self.model_source = model_source
        self.normalizer = normalizer

    def defaults(self) -> dict[str, Any]:
        row = self.database.stock_day.find_one(
            {'market': 'SH', 'code': '600000'}, {'_id': 0, 'date': 1},
            sort=[('date', -1)], max_time_ms=15000)
        today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
        return {'as_of_date': row.get('date') if row else None,
                'target_date': str(today + timedelta(days=1)),
                'date_semantics': 'as_of_date is suggested from SH:600000 RAW only; exchange calendar not verified'}

    def preflight(self, as_of_date: str) -> dict[str, Any]:
        day = date.fromisoformat(as_of_date)
        if day.isoformat() != as_of_date:
            raise ValueError('as_of_date requires YYYY-MM-DD')
        db = self.database
        names = set(db.list_collection_names(maxTimeMS=15000))
        evidence = []
        missing = []
        for name in ('stock_list', 'stock_day', 'stock_day_qfq', 'stock_xdxr',
                     'stock_block', 'index_day', 'financial'):
            count = db.command('collStats', name, maxTimeMS=15000).get('count', 0) if name in names else 0
            state = 'stored' if count else 'unavailable'
            evidence.append({'component': name, 'status': state, 'count': count})
            if not count:
                missing.append(f'{name}: missing or empty')
        active_collection = None
        if 'market_data_tasks' in names:
            active_collection = db.market_data_tasks.find_one(
                {'status': {'$in': ['pending', 'running', 'cancelling']}},
                {'_id': 0, 'task_id': 1, 'status': 1, 'processed': 1, 'total': 1,
                 'current_security': 1}, max_time_ms=15000)
            if active_collection:
                missing.append('market data collection is still running; a stable snapshot is not frozen')
        # Existing documents do not encode these contracts. Do not invent fields,
        # map unrelated industries, reuse current membership or synthesize models.
        unsupported = [
            {'component': 'trading_calendar_and_listing_status', 'status': 'unsupported',
             'reason': 'Verified per-security trading calendar, listing, ST, suspension and price-limit adapter pending.'},
            {'component': 'macro_and_board_flow', 'status': 'unsupported',
             'reason': 'As-of cycle, observed FG, board strength/real-flow and PIT membership adapters pending.'},
            {'component': 'financial_available_at', 'status': 'unsupported',
             'reason': 'Announcement-time, unit-verified financial and northbound snapshots pending.'},
            {'component': 'model_and_overlay', 'status': 'unsupported',
             'reason': 'Parameter-bound model/calibration snapshots and special-overlay applicability pending.'},
        ]
        evidence.extend(unsupported)
        missing.extend(item['reason'] for item in unsupported)
        model_component = self.model_source.describe()
        evidence.append(model_component)
        if model_component['status'] != 'available':
            missing.append('xgb_model_runtime: ' + model_component['reason'])
        # Full typed input loading is not implemented. Scanning every market bar
        # cannot make that gate ready and previously exceeded the query timeout.
        # Unknown coverage is null, never an inferred zero or a receipt proxy.
        coverage_reason = ('Not measured: complete four-layer input loading is unimplemented; '
                           'this preflight does not execute full-market coverage aggregations.')
        evidence.append({'component': 'coverage_statistics', 'status': 'unavailable',
                         'reason': coverage_reason})
        return {
            'status': 'unavailable', 'ready': False, 'as_of_date': as_of_date,
            'database': db.name, 'components': evidence, 'blocking_reasons': missing,
            'raw_securities_observed': None, 'raw_with_at_least_200_bars': None,
            'qfq_snapshot_groups_observed': None,
            'qfq_groups_with_at_least_200_bars': None,
            'coverage_semantics': coverage_reason + ' Storage counts do not prove calendar or PIT completeness.',
            'collection_task': active_collection,
            'data_source': 'configured MongoDB quantaxis; no external or cache fallback',
        }

    def load(self, request: dict[str, str], run_id: str, parameters: Any):
        raise NotImplementedError('Real four-layer inputs are unavailable; inspect preflight blockers first.')

    def read_model_window(self, security_id: str, as_of_date: str):
        """Read one completed security's immutable snapshot; not full-market readiness."""
        day = date.fromisoformat(as_of_date)
        if day.isoformat() != as_of_date or security_id.count(':') != 1:
            raise ValueError('Explicit identity and ISO date required')
        market, code = security_id.split(':')
        receipt = self.database.market_data_task_items.find_one(
            {'security_id': security_id, 'status': 'completed', 'last_date': as_of_date},
            {'_id': 0}, sort=[('updated_at', -1)], max_time_ms=15000)
        if receipt is None or receipt['rows'] < 200:
            raise ValueError('Completed security readback receipt with at least 200 bars required')
        bounds = {'$gte': receipt['first_date'], '$lte': as_of_date}
        query = {'market': market, 'code': code, 'date': bounds}
        adjusted = list(self.database.stock_day_qfq.find(dict(query, snapshot_id=receipt['task_id']),
                        {'_id': 0}, max_time_ms=15000).sort('date', 1).limit(10001))
        raw = list(self.database.stock_day.find(query, {'_id': 0}, max_time_ms=15000)
                   .sort('date', 1).limit(10001))
        if len(raw) > 10000 or len(adjusted) > 10000 or len(adjusted) != receipt['rows']:
            raise ValueError('Snapshot window is incomplete or exceeds 10000-bar bound')
        window = self.normalizer(adjusted, raw, security_id=security_id,
                                 snapshot_id=receipt['task_id'], anchor=day)
        return window, receipt


class MongoSnapshotInputs:
    """Formal MongoDB input snapshot loader.

    The repository is a ``QASU.funnel.input_snapshot.InputSnapshotRepository``
    (or a compatible object). The snapshot stores already-validated contracts,
    so this loader does not re-read market/board/financial collections.
    """

    def __init__(self, repository: Any, *, snapshot_id: str | None = None,
                 as_of_date: str | None = None):
        self.repository = repository
        self.snapshot_id = snapshot_id
        self.as_of_date = as_of_date

    def preflight(self, as_of_date: str | None = None) -> dict[str, Any]:
        report = dict(self.repository.preflight(self.snapshot_id, as_of_date or self.as_of_date))
        meta = self.repository.meta(self.snapshot_id, as_of_date or self.as_of_date)
        if meta is not None and meta.get('parameter_hash'):
            report['parameter_hash'] = meta['parameter_hash']
            report['parameter_version'] = meta.get('parameter_version')
        if meta is None:
            report.setdefault('blocking_reasons', []).append('snapshot metadata missing')
        return report

    def load(self, request: dict[str, Any], run_id: str, parameters: Any):
        from dataclasses import replace
        from decimal import Decimal

        as_of = request.get('as_of_date') or self.as_of_date
        context, market, stocks, meta = self.repository.load(self.snapshot_id, as_of)
        if as_of and context.as_of_date.isoformat() != as_of:
            raise ValueError('snapshot as_of_date mismatch')
        expected_hash = meta.get('parameter_hash')
        if expected_hash and expected_hash != getattr(parameters, 'hash', None):
            raise ValueError('snapshot parameter hash differs from active parameters')
        budget = request.get('budget_yuan')
        if budget is not None:
            context = replace(context, run_id=run_id, budget_yuan=Decimal(str(budget)))
        else:
            context = replace(context, run_id=run_id)
        return context, market, stocks
