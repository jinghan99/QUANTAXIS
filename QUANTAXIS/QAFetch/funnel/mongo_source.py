"""MongoDB-native funnel data reader.

The reader mirrors the ``SourcePgReader`` method set so the existing strategy
input adapter can run without PostgreSQL. It reads only isolated ``funnel_*``
collections plus the existing RAW/QFQ bar collections written by the formal
daily collection task. Missing data raises an explicit error; it never falls
back to PostgreSQL, cache or member aggregate silently.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from QUANTAXIS.QAFetch.funnel.source_pg import as_date

SHANGHAI = ZoneInfo('Asia/Shanghai')


class MongoSourceError(ValueError):
    """MongoDB funnel data is missing, stale or inconsistent."""


class MongoFunnelReader:
    source_name = 'mongo'

    def __init__(self, database: Any, *, qfq_snapshot_id: str | None = None,
                 board_flow_source: str = 'sina'):
        if database.name != 'quantaxis':
            raise ValueError('funnel data must use the configured quantaxis database')
        self.db = database
        self.qfq_snapshot_id = qfq_snapshot_id
        self.board_flow_source = board_flow_source
        self._task_cache: dict[str, Any] | None = None

    # -------------------------------------------------------------- snapshot
    @staticmethod
    def _task_date(task: dict[str, Any]) -> str | None:
        return str(task.get('as_of_date') or task.get('end_date') or '')[:10] or None

    def _task(self, as_of: date) -> dict[str, Any]:
        if self._task_cache is not None:
            return self._task_cache
        if self.qfq_snapshot_id:
            task = self.db.funnel_bar_snapshots.find_one({'_id': self.qfq_snapshot_id})
            if task is None:
                raise MongoSourceError(
                    f'explicit funnel bar snapshot not found: {self.qfq_snapshot_id}')
            if self._task_date(task) != as_of.isoformat():
                raise MongoSourceError(
                    f'funnel bar snapshot {self.qfq_snapshot_id} ends '
                    f'{self._task_date(task)}, not {as_of.isoformat()}')
            self._task_cache = task
            return task
        candidates = list(self.db.funnel_bar_snapshots.find(
            {'status': {'$in': ['completed', 'partial']},
             'as_of_date': as_of.isoformat()},
            max_time_ms=15000).sort('created_at', -1).limit(20))
        if not candidates:
            raise MongoSourceError(
                f'no completed/partial funnel bar snapshot ending {as_of.isoformat()}')
        candidates = [item for item in candidates
                      if int(item.get('security_count') or 0) >= 50]
        if not candidates:
            raise MongoSourceError(
                f'funnel bar snapshots ending {as_of.isoformat()} have fewer than 50 '
                'successful securities')
        task = candidates[0]
        self._task_cache = task
        return task

    @property
    def snapshot_id(self) -> str:
        if self._task_cache is None:
            raise MongoSourceError('funnel bar snapshot has not been resolved')
        return str(self._task_cache['_id'])

    def snapshot_dates(self, as_of: date) -> list[str]:
        """Return the sorted QFQ trading dates available in the resolved snapshot."""
        task = self._task(as_of)
        rows = self.db.funnel_bars.distinct(
            'date', {'snapshot_id': str(task['_id']), 'adjustment': 'qfq',
                     'date': {'$lte': as_of.isoformat()}}, maxTimeMS=30000)
        return sorted(str(value) for value in rows)

    # -------------------------------------------------------------- preflight
    def preflight(self, as_of: date) -> dict[str, Any]:
        components = []
        missing = []
        try:
            task = self._task(as_of)
            components.append({'component': 'funnel_bar_snapshot', 'status': 'stored',
                               'snapshot_id': task['_id'],
                               'start_date': task.get('start_date'),
                               'end_date': task.get('end_date'),
                               'security_count': task.get('security_count'),
                               'failed_count': task.get('failed_count')})
        except Exception as exc:
            components.append({'component': 'funnel_bar_snapshot', 'status': 'unavailable',
                               'reason': f'{type(exc).__name__}: {exc}'})
            missing.append('funnel_bar_snapshot')
            task = None
        if task is not None:
            snapshot_id = str(task['_id'])
            qfq = self.db.funnel_bars.find_one(
                {'snapshot_id': snapshot_id, 'date': as_of.isoformat(),
                 'adjustment': 'qfq', 'amount': {'$gt': 0}},
                {'_id': 1}, max_time_ms=15000)
            components.append({'component': 'funnel_qfq_bars',
                               'status': 'stored' if qfq else 'unavailable',
                               'sample_date': as_of.isoformat()})
            if not qfq:
                missing.append('funnel_qfq_bars')
            raw = self.db.funnel_bars.find_one(
                {'snapshot_id': snapshot_id, 'security_id': 'SH:600000',
                 'date': as_of.isoformat(), 'adjustment': 'raw'},
                {'_id': 1}, max_time_ms=15000)
            components.append({'component': 'funnel_raw_bars',
                               'status': 'stored' if raw else 'unavailable'})
            if not raw:
                missing.append('funnel_raw_bars')
        try:
            membership_date = self.latest_membership_date(as_of)
            components.append({'component': 'funnel_board_membership',
                               'status': 'stored',
                               'as_of_date': membership_date.isoformat()})
        except Exception as exc:
            components.append({'component': 'funnel_board_membership',
                               'status': 'unavailable',
                               'reason': f'{type(exc).__name__}: {exc}'})
            missing.append('funnel_board_membership')
        try:
            benchmark = self.db.funnel_benchmark_klines.find_one(
                {'benchmark_id': 'tencent:sh_comp', 'bar_time': {'$lte': as_of.isoformat()}},
                {'_id': 1}, sort=[('bar_time', -1)], max_time_ms=15000)
            components.append({'component': 'funnel_benchmark',
                               'status': 'stored' if benchmark else 'unavailable'})
            if not benchmark:
                missing.append('funnel_benchmark')
        except Exception as exc:
            components.append({'component': 'funnel_benchmark',
                               'status': 'unavailable',
                               'reason': f'{type(exc).__name__}: {exc}'})
            missing.append('funnel_benchmark')
        financial = self.db.funnel_financial_reports.find_one(
            {'publish_date_estimate': {'$lte': as_of.isoformat()}},
            {'_id': 1}, max_time_ms=15000)
        components.append({'component': 'funnel_financial_reports',
                           'status': 'stored' if financial else 'unavailable'})
        if not financial:
            missing.append('funnel_financial_reports')
        flow = self.db.board_flow_snapshots.find_one(
            {'source': self.board_flow_source, 'as_of_date': as_of.isoformat(),
             'active': {'$ne': False}}, {'_id': 1}, max_time_ms=15000)
        components.append({'component': 'board_flow_snapshot',
                           'status': 'stored' if flow else 'unavailable'})
        if not flow:
            missing.append('board_flow_snapshot')
        return {
            'status': 'ready' if not missing else 'unavailable',
            'ready': not missing, 'as_of_date': as_of.isoformat(),
            'source': 'MongoDB quantaxis funnel collections',
            'components': components, 'blocking_reasons': missing,
        }

    # --------------------------------------------------------------- universe
    def universe(self, as_of: date, limit: int = 200,
                 extra_securities: Sequence[str] = ()) -> list[dict[str, Any]]:
        task = self._task(as_of)
        snapshot_id = str(task['_id'])
        rows = list(self.db.funnel_bars.find(
            {'snapshot_id': snapshot_id, 'date': as_of.isoformat(),
             'adjustment': 'qfq', 'amount': {'$gt': 0}},
            {'_id': 0, 'market': 1, 'code': 1, 'security_id': 1, 'amount': 1},
            max_time_ms=30000).sort('amount', -1).limit(int(limit)))
        result = [{'security_id': row.get('security_id') or
                   f"{row['market']}:{row['code']}",
                   'code': row['code'], 'exchange': row['market'],
                   'amount': float(row['amount'])} for row in rows]
        seen = {item['security_id'] for item in result}
        for security_id in extra_securities:
            if security_id in seen:
                continue
            market, code = security_id.split(':')
            row = self.db.funnel_bars.find_one(
                {'snapshot_id': snapshot_id, 'security_id': security_id,
                 'date': as_of.isoformat(), 'adjustment': 'qfq'},
                {'_id': 0, 'market': 1, 'code': 1, 'security_id': 1, 'amount': 1},
                max_time_ms=15000)
            if row:
                result.append({'security_id': security_id, 'code': code,
                               'exchange': market, 'amount': float(row.get('amount') or 0.0)})
                seen.add(security_id)
        if len(result) < 50:
            raise MongoSourceError(
                f'fewer than 50 QFQ securities with amount on {as_of.isoformat()}')
        return result

    # ------------------------------------------------------------------- bars
    def bars(self, base_table: str, security_id: str, as_of: date,
             limit: int = 260) -> list[dict[str, Any]]:
        market, code = security_id.split(':')
        qfq = 'qfq' in base_table
        task = self._task(as_of)
        query = {'snapshot_id': str(task['_id']), 'security_id': security_id,
                 'adjustment': 'qfq' if qfq else 'raw',
                 'date': {'$lte': as_of.isoformat()}}
        rows = list(self.db.funnel_bars.find(
            query, {'_id': 0}, max_time_ms=15000).sort('date', -1).limit(int(limit)))
        if not rows:
            raise MongoSourceError(
                f'no {"QFQ" if qfq else "RAW"} bars for {security_id} <= {as_of.isoformat()}')
        result = []
        for row in reversed(rows):
            item = dict(row)
            item['date'] = as_date(item.get('date'))
            item['security_id'] = item.get('security_id') or security_id
            item['code'] = item.get('code') or code
            item['exchange'] = item.get('market') or market
            result.append(item)
        return result

    def qfq_versions(self, security_id: str, as_of: date,
                     limit: int = 260) -> list[str]:
        task = self._task(as_of)
        row = self.db.funnel_bars.find_one(
            {'snapshot_id': str(task['_id']), 'security_id': security_id,
             'adjustment': 'qfq', 'date': {'$lte': as_of.isoformat()}},
            {'_id': 0, 'algorithm': 1, 'snapshot_id': 1, 'anchor': 1},
            sort=[('date', -1)], max_time_ms=15000)
        if row is None:
            raise MongoSourceError(f'no QFQ version for {security_id}')
        return [f"{row.get('snapshot_id') or task['_id']}:"
                f"{row.get('algorithm') or 'unknown'}"]

    def liquidity_floor(self, as_of: date, quantile: float = 0.3,
                        min_yi: float = 1.5) -> float:
        task = self._task(as_of)
        rows = self.db.funnel_bars.find(
            {'snapshot_id': str(task['_id']), 'date': as_of.isoformat(),
             'adjustment': 'qfq', 'amount': {'$gt': 0}},
            {'_id': 0, 'amount': 1}, max_time_ms=30000)
        amounts = sorted(float(row['amount']) / 1e8 for row in rows)
        if not amounts:
            raise MongoSourceError('no QFQ amounts for liquidity floor')
        index = min(len(amounts) - 1,
                    max(0, int(float(quantile) * (len(amounts) - 1))))
        return max(float(min_yi), amounts[index])

    # -------------------------------------------------------------- benchmark
    def benchmark(self, as_of: date) -> tuple[float, float]:
        rows = list(self.db.funnel_benchmark_klines.find(
            {'benchmark_id': 'tencent:sh_comp',
             'bar_time': {'$lte': as_of.isoformat()}},
            {'_id': 0, 'bar_time': 1, 'close': 1},
            max_time_ms=15000).sort('bar_time', -1).limit(21))
        if len(rows) < 20:
            raise MongoSourceError('benchmark has fewer than 20 rows')
        closes = [float(row['close']) for row in rows]
        return closes[0], sum(closes[:20]) / 20.0

    # ------------------------------------------------------------- membership
    def latest_membership_date(self, as_of: date) -> date:
        row = self.db.funnel_board_memberships.find_one(
            {'as_of_date': {'$lte': as_of.isoformat()},
             'active': {'$ne': False}},
            {'as_of_date': 1}, sort=[('as_of_date', -1)], max_time_ms=15000)
        value = as_date(row['as_of_date']) if row else None
        if value is None:
            raise MongoSourceError('no board membership snapshot at or before as_of')
        return value

    def _definitions(self) -> dict[str, dict[str, Any]]:
        return {str(row['board_id']): row for row in
                self.db.funnel_board_definitions.find(
                    {'active': {'$ne': False}}, {'_id': 0}, max_time_ms=15000)}

    def _flow_scores(self, as_of: date) -> tuple[dict[str, float], dict[str, float]]:
        run = self.db.board_flow_runs.find_one(
            {'source': self.board_flow_source, 'as_of_date': as_of.isoformat(),
             'status': 'completed'}, {'_id': 1}, sort=[('created_at', -1)],
            max_time_ms=15000)
        query: dict[str, Any] = {'source': self.board_flow_source,
                                 'as_of_date': as_of.isoformat(),
                                 'active': {'$ne': False}}
        if run is not None:
            query['run_id'] = run['_id']
        by_name: dict[str, float] = {}
        by_code: dict[str, float] = {}
        for row in self.db.board_flow_snapshots.find(
                query, {'_id': 0, 'board_name': 1, 'board_code': 1,
                        'board_flow_score': 1}, max_time_ms=15000):
            score = float(row['board_flow_score'])
            by_name[str(row['board_name'])] = score
            if row.get('board_code'):
                by_code[str(row['board_code'])] = score
        return by_name, by_code

    def boards(self, codes: Sequence[str], as_of: date,
               membership_date: date | None = None,
               score_date: date | None = None) -> dict[str, dict[str, Any]]:
        membership_date = membership_date or self.latest_membership_date(as_of)
        codes = {str(code) for code in codes}
        definitions = self._definitions()
        flow_by_name, flow_by_code = self._flow_scores(as_of)
        rows = list(self.db.funnel_board_memberships.find(
            {'as_of_date': membership_date.isoformat(),
             'active': {'$ne': False}},
            {'_id': 0}, max_time_ms=30000))
        counts: dict[str, int] = {}
        observed: dict[str, str] = {}
        for row in rows:
            counts[row['board_id']] = counts.get(row['board_id'], 0) + 1
            if row.get('observed_at'):
                observed[row['board_id']] = max(
                    observed.get(row['board_id'], ''), str(row['observed_at']))
        result: dict[str, dict[str, Any]] = {}
        industries: dict[str, dict[str, Any]] = {}
        for row in rows:
            if row.get('code') not in codes:
                continue
            definition = definitions.get(row['board_id'])
            if definition is None:
                continue
            score = flow_by_code.get(str(definition.get('board_code') or ''))
            if score is None:
                score = flow_by_name.get(str(definition.get('board_name') or ''))
            item = {
                'name': definition['board_name'],
                'type': definition.get('board_type'),
                'strength': score,
                'money': score,
                'members': counts.get(row['board_id'], 0),
                'version': 'sina_board_flow_v1',
                'is_flow_proxy': False,
                'metadata': {
                    'board_id': row['board_id'],
                    'board_code': definition.get('board_code'),
                    'membership_date': membership_date.isoformat(),
                    'membership_observed_at': observed.get(row['board_id']),
                    'flow_source': self.board_flow_source,
                },
            }
            current = result.get(row['code'])
            if current is None or (item['strength'] or 0) > (current['strength'] or 0):
                result[row['code']] = item
            if item['type'] == 'industry':
                candidate = {
                    'name': item['name'],
                    'board_id': item['metadata'].get('board_id'),
                    'board_code': item['metadata'].get('board_code'),
                    'members': item['members'],
                }
                existing = industries.get(row['code'])
                if existing is None or (candidate['members'], str(candidate['board_id'] or '')) < (
                        existing['members'], str(existing['board_id'] or '')):
                    industries[row['code']] = candidate
        for code, item in result.items():
            item['industry'] = industries.get(code)
        return result

    def board_members(self, board_names: Sequence[str], as_of: date) -> dict[str, list[str]]:
        definitions = self._definitions()
        wanted = {str(name) for name in board_names}
        by_id = {board_id: row['board_name'] for board_id, row in definitions.items()
                 if row.get('board_name') in wanted}
        result: dict[str, list[str]] = {name: [] for name in wanted}
        for row in self.db.funnel_board_memberships.find(
                {'as_of_date': as_of.isoformat(), 'active': {'$ne': False},
                 'board_id': {'$in': list(by_id)}},
                {'_id': 0, 'board_id': 1, 'code': 1}, max_time_ms=30000):
            name = by_id.get(row['board_id'])
            if name:
                result.setdefault(name, []).append(str(row['code']))
        for name in result:
            result[name] = sorted(set(result[name]))
        return result

    def board_flow(self, board_name: str, as_of: date,
                   codes: Sequence[str]) -> dict[str, float]:
        raise MongoSourceError(
            'Mongo source does not implement member aggregate board flow; '
            'use --board-flow-mode snapshot')

    # --------------------------------------------------------------- reports
    def reports(self, security_id: str, as_of: date) -> list[dict[str, Any]]:
        rows = list(self.db.funnel_financial_reports.find(
            {'security_id': security_id,
             'publish_date_estimate': {'$lte': as_of.isoformat()}},
            {'_id': 0}, max_time_ms=15000)
            .sort('report_date', -1).limit(8))
        result = []
        seen = set()
        for row in rows:
            report_date = row['report_date']
            if report_date in seen:
                continue
            seen.add(report_date)
            item = dict(row)
            item['report_date'] = as_date(item.get('report_date'))
            item['publish_date'] = as_date(
                item.get('publish_date') or item.get('publish_date_estimate'))
            item['roe'] = item.get('roe_pct')
            item['std'] = item.get('std') or {}
            result.append(item)
        return result
