"""Strict point-in-time data audit for funnel research runs.

Every component must be present as of the decision date.  Nothing is silently
backfilled or replaced by a later snapshot; missing evidence makes the run
``unavailable`` for strict-PIT backtest acceptance.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

MIN_BARS_SECURITIES = 1000
MIN_MEMBERSHIP_ROWS = 1000
MIN_FLOW_BOARDS = 50
MIN_FLOW_COVERAGE = 0.90
MIN_FINANCIAL_SECURITIES = 1000
MIN_BENCHMARK_ROWS = 20
MIN_CALENDAR_DAYS = 200
MIN_QFQ_SECURITIES = 1000
MIN_RUN_CANDIDATES = 1000


class PitAuditError(ValueError):
    """The requested run or date cannot be audited."""


class PitUnavailable(RuntimeError):
    """Strict-PIT audit failed; the run must not enter an accepted backtest."""

    def __init__(self, audit: dict[str, Any]):
        self.audit = audit
        super().__init__('; '.join(audit.get('blocking_reasons') or ['PIT audit failed']))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _component(name: str, status: str, observed: Any, required: Any,
               reason: str | None = None) -> dict[str, Any]:
    return {'component': name, 'status': status, 'observed': observed,
            'required': required, 'reason': reason}


class PitAuditor:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('PIT audit must use the configured quantaxis database')
        self.db = database

    def _bars(self, as_of: str) -> dict[str, Any]:
        snapshot = self.db.funnel_bar_snapshots.find_one(
            {'as_of_date': as_of, 'status': {'$in': ['completed', 'partial']}},
            {'_id': 1, 'security_count': 1, 'failed_count': 1, 'status': 1},
            sort=[('created_at', -1)], max_time_ms=15000)
        if not snapshot:
            return _component('funnel_bars', 'unavailable', 0, MIN_BARS_SECURITIES,
                              'no completed/partial funnel bar snapshot for as_of')
        observed = int(snapshot.get('security_count') or 0)
        rows_present = self.db.funnel_bars.find_one(
            {'snapshot_id': str(snapshot.get('_id')), 'date': as_of, 'adjustment': 'qfq'},
            {'_id': 1}, max_time_ms=15000) is not None
        status = ('available' if observed >= MIN_BARS_SECURITIES and rows_present
                  else 'unavailable')
        reason = None
        if status != 'available':
            reason = ('no funnel_bars rows for as_of' if not rows_present
                      else 'snapshot security_count below full-market floor')
        return _component('funnel_bars', status,
                          {'securities': observed, 'rows_present': rows_present},
                          MIN_BARS_SECURITIES, reason)

    def _membership(self, as_of: str) -> dict[str, Any]:
        observed = int(self.db.funnel_board_memberships.count_documents(
            {'as_of_date': as_of, 'active': {'$ne': False}}, maxTimeMS=30000))
        run = self.db.funnel_board_data_runs.find_one(
            {'as_of_date': as_of, 'status': 'completed'}, {'_id': 0, 'board_count': 1},
            sort=[('created_at', -1)], max_time_ms=15000)
        status = 'available' if observed >= MIN_MEMBERSHIP_ROWS and run else 'unavailable'
        reason = None if status == 'available' else 'no completed membership snapshot for as_of'
        return _component('board_membership', status, observed, MIN_MEMBERSHIP_ROWS, reason)

    def _board_flow(self, as_of: str) -> dict[str, Any]:
        run = self.db.board_flow_runs.find_one(
            {'as_of_date': as_of, 'status': 'completed'},
            {'_id': 0, 'source': 1}, sort=[('created_at', -1)], max_time_ms=15000)
        if not run:
            return _component('board_flow', 'unavailable', 0, MIN_FLOW_BOARDS,
                              'no completed real board-flow run for as_of')
        rows = list(self.db.board_flow_snapshots.find(
            {'source': run.get('source'), 'as_of_date': as_of, 'active': {'$ne': False}},
            {'_id': 0, 'is_proxy': 1, 'coverage_ratio': 1}, max_time_ms=30000))
        observed = len(rows)
        proxy = sum(1 for row in rows if row.get('is_proxy') is True)
        coverage = min((float(row.get('coverage_ratio') or 0) for row in rows), default=0.0)
        if observed < MIN_FLOW_BOARDS:
            status, reason = 'unavailable', 'too few board-flow rows'
        elif proxy:
            status, reason = 'unavailable', f'{proxy} board-flow rows are proxy, strict PIT requires real flow'
        elif coverage < MIN_FLOW_COVERAGE:
            status, reason = 'unavailable', f'max board-flow coverage {coverage:.3f} below floor'
        else:
            status, reason = 'available', None
        return _component('board_flow', status,
                          {'rows': observed, 'proxy_rows': proxy, 'coverage': round(coverage, 4)},
                          {'rows': MIN_FLOW_BOARDS, 'proxy_rows': 0,
                           'coverage': MIN_FLOW_COVERAGE}, reason)

    def _financial(self, as_of: str) -> dict[str, Any]:
        observed = int(self.db.funnel_financial_reports.count_documents(
            {'publish_date_estimate': {'$lte': as_of}}, maxTimeMS=30000))
        status = 'available' if observed >= MIN_FINANCIAL_SECURITIES else 'unavailable'
        reason = None if status == 'available' else 'not enough PIT financial reports by estimated publication'
        return _component('financial', status, observed, MIN_FINANCIAL_SECURITIES, reason)

    def _benchmark(self, as_of: str) -> dict[str, Any]:
        observed = int(self.db.funnel_benchmark_klines.count_documents(
            {'bar_time': {'$lte': as_of}}, maxTimeMS=15000))
        exact = self.db.funnel_benchmark_klines.find_one(
            {'bar_time': as_of}, {'_id': 1}, max_time_ms=15000) is not None
        status = 'available' if observed >= MIN_BENCHMARK_ROWS and exact else 'unavailable'
        reason = None if status == 'available' else 'benchmark missing rows or exact as_of close'
        return _component('benchmark', status,
                          {'rows': observed, 'as_of_row': exact}, MIN_BENCHMARK_ROWS, reason)

    def _calendar(self, as_of: str) -> dict[str, Any]:
        observed = int(self.db.trading_calendar_days.count_documents(
            {'environment': 'dev', 'market': 'SH', 'date': {'$lte': as_of}}, maxTimeMS=15000))
        status = 'available' if observed >= MIN_CALENDAR_DAYS else 'unavailable'
        return _component('calendar', status, observed, MIN_CALENDAR_DAYS,
                          None if status == 'available' else 'trading calendar too short')

    def _qfq(self, as_of: str) -> dict[str, Any]:
        observed = int(self.db.stock_day_qfq_canonical.count_documents(
            {'status': 'completed', 'last_date': {'$gte': as_of}}, maxTimeMS=15000))
        status = 'available' if observed >= MIN_QFQ_SECURITIES else 'unavailable'
        return _component('qfq_canonical', status, observed, MIN_QFQ_SECURITIES,
                          None if status == 'available' else 'canonical QFQ coverage below floor')

    def _model(self, as_of: str, run: dict[str, Any] | None,
               candidates: list[dict[str, Any]] | None) -> dict[str, Any]:
        versions = set()
        if run:
            value = (run.get('result') or {}).get('model_version')
            if value:
                versions.add(str(value))
        for candidate in candidates or []:
            value = (candidate.get('details') or {}).get('model_version')
            if value:
                versions.add(str(value))
        if not versions:
            return _component('model', 'unavailable', {'versions': []}, 1,
                              'no model version recorded at run or candidate level')
        if len(versions) > 1:
            return _component('model', 'unavailable', {'versions': sorted(versions)}, 1,
                              'mixed model versions within one run')
        version = next(iter(versions))
        row = self.db.funnel_model_versions.find_one(
            {'model_version': version}, {'_id': 0, 'manifest': 1}, max_time_ms=15000)
        if not row:
            return _component('model', 'unavailable', {'versions': [version]}, 1,
                              'model version is not registered')
        manifest = row.get('manifest') or {}
        training_end = manifest.get('training_end_date_upper_bound')
        available = manifest.get('availability_date')
        if not training_end or not available:
            return _component('model', 'unavailable',
                              {'version': version, 'training_end': training_end,
                               'availability': available}, 1,
                              'model manifest lacks PIT training/availability bounds')
        if training_end >= as_of:
            return _component('model', 'unavailable',
                              {'version': version, 'training_end': training_end}, 1,
                              'model training end is not before as_of')
        if available > as_of:
            return _component('model', 'unavailable',
                              {'version': version, 'availability': available}, 1,
                              'model was not available by as_of')
        return _component('model', 'available',
                          {'version': version, 'training_end': training_end,
                           'availability': available,
                           'production_eligible': bool(manifest.get('production_eligible'))}, 1)

    def _run_scope(self, run: dict[str, Any] | None,
                   candidates: list[dict[str, Any]] | None) -> dict[str, Any]:
        if not run:
            return _component('run_scope', 'available', None, None)
        count = int((run.get('result') or {}).get('candidate_count') or 0)
        if not count and run.get('run_id'):
            count = int(self.db.funnel_scan_candidates.count_documents(
                {'run_id': run['run_id'], 'environment': 'dev'}, maxTimeMS=30000))
        if not count:
            count = len(candidates or [])
        if count < MIN_RUN_CANDIDATES:
            return _component('run_scope', 'unavailable', count, MIN_RUN_CANDIDATES,
                              'run is a limited/smoke scan, not full-market')
        if not run.get('parameter_version') or not run.get('parameter_hash'):
            return _component('run_scope', 'unavailable',
                              {'parameter_version': run.get('parameter_version'),
                               'parameter_hash': run.get('parameter_hash')}, 1,
                              'run lacks parameter version/hash lineage')
        return _component('run_scope', 'available', count, MIN_RUN_CANDIDATES)

    def audit(self, as_of: str, *, run: dict[str, Any] | None = None,
              candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        try:
            date.fromisoformat(as_of)
        except ValueError as exc:
            raise PitAuditError('as_of must be YYYY-MM-DD') from exc
        components = [
            self._bars(as_of), self._membership(as_of), self._board_flow(as_of),
            self._financial(as_of), self._benchmark(as_of), self._calendar(as_of),
            self._qfq(as_of),
        ]
        if run is not None:
            components.extend([self._model(as_of, run, candidates),
                               self._run_scope(run, candidates)])
        blocking = [item['reason'] for item in components
                    if item['status'] == 'unavailable' and item.get('reason')]
        ready = not blocking
        status = 'ready' if ready else ('partial' if any(
            item['status'] == 'available' for item in components) else 'unavailable')
        return {
            'as_of_date': as_of, 'run_id': (run or {}).get('run_id'),
            'data_mode': 'pit', 'status': status, 'ready': ready,
            'components': components, 'blocking_reasons': blocking,
            'audited_at': _now(),
        }

    def audit_run(self, run: str | dict[str, Any]) -> dict[str, Any]:
        run_id = run.get('run_id') if isinstance(run, dict) else str(run)
        if not run_id:
            raise PitAuditError('run_id is required')
        document = self.db.funnel_scan_runs.find_one(
            {'run_id': run_id, 'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)
        if document is None:
            raise PitAuditError('run not found')
        run = document
        as_of = str((run.get('parameters') or {}).get('as_of_date') or '')
        if not as_of:
            raise PitAuditError('run has no as_of_date')
        run_status = str(run.get('status') or '')
        if run_status not in ('completed', 'partial'):
            pending = run_status in ('pending', 'running')
            reason = ('run is still running; strict PIT audit applies after completion'
                      if pending else
                      f'run status {run_status or "unknown"} is not completed/partial')
            return {
                'as_of_date': as_of, 'run_id': run_id, 'data_mode': 'pit',
                'status': 'pending' if pending else 'unavailable', 'ready': False,
                'components': [_component('run_state', 'pending' if pending else 'unavailable',
                                          run_status, 'completed|partial', reason)],
                'blocking_reasons': [reason], 'audited_at': _now(),
            }
        candidates = list(self.db.funnel_scan_candidates.find(
            {'run_id': run_id, 'environment': 'dev', 'signal': {'$in': ['buy', 'watch']}},
            {'_id': 0, 'details.model_version': 1}, max_time_ms=30000))
        audit = self.audit(as_of, run=run, candidates=candidates)
        audit['run_id'] = run_id
        return audit
