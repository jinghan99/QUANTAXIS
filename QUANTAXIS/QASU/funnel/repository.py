"""Explicit dev research persistence; no reads from source market feeds or strategy calculation."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import re
from typing import Any
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

TERMINAL = ('completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled')


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScanConflict(RuntimeError):
    pass


class ScanRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('configured quantaxis database required')
        self.db = database

    def initialize(self) -> None:
        """DDL/write operation. Called only by the explicitly enabled launcher."""
        self.db.funnel_scan_runs.create_index('active_key', unique=True,
                                             partialFilterExpression={'active_key': {'$exists': True}})
        self.db.funnel_scan_runs.create_index([('environment', ASCENDING), ('created_at', DESCENDING)])
        self.db.funnel_scan_candidates.create_index([('run_id', ASCENDING), ('security_id', ASCENDING)], unique=True)
        self.db.funnel_scan_candidates.create_index([('security_id', ASCENDING), ('signal', ASCENDING)])
        self.db['funnel_scan_logs'].create_index(
            [('run_id', ASCENDING), ('sequence', ASCENDING)], unique=True)
        self.db['funnel_scan_logs'].create_index(
            [('run_id', ASCENDING), ('created_at', ASCENDING)])

    def create(self, task: dict[str, Any]) -> None:
        try:
            self.db.funnel_scan_runs.insert_one(dict(task, active_key='dev:funnel'))
        except DuplicateKeyError as exc:
            raise ScanConflict('A dev funnel scan is already active; inspect or cancel it first.') from exc

    def update(self, run_id: str, *, terminal: bool = False, **fields: Any) -> None:
        update = {'$set': dict(fields, updated_at=now())}
        if terminal:
            update['$unset'] = {'active_key': ''}
        self.db.funnel_scan_runs.update_one({'_id': run_id, 'environment': 'dev'}, update)

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.funnel_scan_runs.find_one({'_id': run_id, 'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)

    def runs(self) -> list[dict[str, Any]]:
        fields = {
            '_id': 0, 'run_id': 1, 'strategy_id': 1, 'environment': 1, 'mode': 1,
            'status': 1, 'phase': 1, 'parameters': 1, 'created_at': 1, 'updated_at': 1,
            'finished_at': 1, 'processed': 1, 'total': 1, 'current_security': 1,
            'parameter_version': 1, 'parameter_hash': 1, 'source_commit': 1,
            'production_eligible': 1, 'result': 1, 'error': 1, 'error_type': 1,
            'blocking_reasons': 1, 'heartbeat_at': 1, 'stale_reason': 1, 'active_key': 1,
        }
        rows = list(self.db.funnel_scan_runs.find({'environment': 'dev'}, fields, max_time_ms=15000)
                    .sort('created_at', DESCENDING).limit(20))
        counts = self._signal_counts([row['run_id'] for row in rows if row.get('run_id')])
        statuses = self._status_counts([row['run_id'] for row in rows if row.get('run_id')])
        for row in rows:
            cached = (row.get('result') or {}).get('signal_counts')
            row['signal_counts'] = cached if isinstance(cached, dict) else counts.get(row.get('run_id'), {})
            cached_status = (row.get('result') or {}).get('status_counts')
            row['status_counts'] = (cached_status if isinstance(cached_status, dict)
                                    else statuses.get(row.get('run_id'), {}))
        return rows

    def _signal_counts(self, run_ids: list[str]) -> dict[str, dict[str, int]]:
        return self._group_counts(run_ids, 'signal')

    def _status_counts(self, run_ids: list[str]) -> dict[str, dict[str, int]]:
        return self._group_counts(run_ids, 'status')

    def run_counts(self, run_id: str) -> dict[str, dict[str, int]]:
        """Signal/status counts for one run, used by the detail page."""
        return {'signal_counts': self._signal_counts([run_id]).get(run_id, {}),
                'status_counts': self._status_counts([run_id]).get(run_id, {})}

    def _group_counts(self, run_ids: list[str], field: str) -> dict[str, dict[str, int]]:
        if not run_ids:
            return {}
        pipeline = [
            {'$match': {'run_id': {'$in': run_ids}, 'environment': 'dev'}},
            {'$group': {'_id': {'run_id': '$run_id', field: '$' + field}, 'count': {'$sum': 1}}},
        ]
        counts: dict[str, dict[str, int]] = {}
        for row in self.db.funnel_scan_candidates.aggregate(pipeline):
            key = row['_id'].get('run_id')
            value = row['_id'].get(field) or 'unknown'
            counts.setdefault(key, {})[value] = int(row.get('count', 0))
        return counts

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        self.db.funnel_scan_runs.update_one(
            {'_id': run_id, 'environment': 'dev', 'status': {'$nin': list(TERMINAL)}},
            {'$set': {'cancel_requested': True, 'updated_at': now()}})
        return self.run(run_id)

    def heartbeat(self, run_id: str, instance_id: str) -> None:
        """Refresh liveness only; it never claims scoring progress."""
        self.db.funnel_scan_runs.update_one(
            {'_id': run_id, 'environment': 'dev', 'instance_id': instance_id,
             'status': {'$nin': list(TERMINAL)}},
            {'$set': {'heartbeat_at': now()}})

    def finalize(self, run_id: str, *, status: str, error_type: str, reason: str,
                 result: dict[str, Any] | None = None) -> bool:
        """Move an orphaned non-terminal run to a terminal state and free its slot."""
        fields: dict[str, Any] = {
            'status': status, 'phase': 'failed' if status == 'failed' else 'finished',
            'error_type': error_type, 'error': reason, 'stale_reason': reason,
            'finished_at': now(), 'updated_at': now(),
        }
        if result is not None:
            fields['result'] = result
        outcome = self.db.funnel_scan_runs.update_one(
            {'_id': run_id, 'environment': 'dev', 'status': {'$nin': list(TERMINAL)}},
            {'$set': fields, '$unset': {'active_key': ''}})
        return bool(outcome.modified_count)

    def expire_stale(self, max_age_seconds: int, *, reason: str,
                     exclude_instance: str | None = None,
                     exclude_run: str | None = None) -> int:
        """Fail runs without a fresh heartbeat; used by startup recovery and the watchdog."""
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=int(max_age_seconds))).isoformat()
        criteria: dict[str, Any] = {
            'environment': 'dev', 'status': {'$nin': list(TERMINAL)},
            '$or': [
                {'heartbeat_at': {'$lt': cutoff}},
                {'heartbeat_at': {'$exists': False}, 'updated_at': {'$lt': cutoff}},
            ],
        }
        if exclude_instance:
            criteria['instance_id'] = {'$ne': exclude_instance}
        if exclude_run:
            # 看门狗本 tick 刚刷新过心跳的运行不能在同一次 tick 内被判死。
            criteria['_id'] = {'$ne': exclude_run}
        outcome = self.db.funnel_scan_runs.update_many(criteria, {
            '$set': {'status': 'failed', 'phase': 'failed', 'error_type': 'StaleRun',
                     'error': reason, 'stale_reason': reason,
                     'finished_at': now(), 'updated_at': now()},
            '$unset': {'active_key': ''},
        })
        return int(outcome.modified_count)

    def save_result(self, run_id: str, result: dict[str, Any]) -> None:
        from pymongo import UpdateOne
        rows = result.get('candidates', [])
        for offset in range(0, len(rows), 100):
            batch = rows[offset:offset + 100]
            self.db.funnel_scan_candidates.bulk_write([
                UpdateOne({'run_id': run_id, 'security_id': row['security_id']},
                          {'$setOnInsert': dict(row, run_id=run_id, environment='dev')}, upsert=True)
                for row in batch
            ], ordered=True)
        summary = {key: value for key, value in result.items() if key != 'candidates'}
        signals: dict[str, int] = {}
        statuses: dict[str, int] = {}
        totals = []
        for row in rows:
            signal = str(row.get('signal') or 'unknown')
            status = str(row.get('status') or 'unknown')
            signals[signal] = signals.get(signal, 0) + 1
            statuses[status] = statuses.get(status, 0) + 1
            total = (row.get('scores') or {}).get('total')
            if isinstance(total, (int, float)):
                totals.append(float(total))
        summary.update(signal_counts=signals, status_counts=statuses,
                       candidate_count=len(rows),
                       scored_count=sum(1 for row in rows if row.get('status') == 'evaluated'),
                       unavailable_count=statuses.get('unavailable', 0),
                       average_total_score=round(sum(totals) / len(totals), 2) if totals else None)
        self.update(run_id, terminal=True, result=summary, status=result['status'],
                    phase='finished', processed=len(rows), total=len(rows), finished_at=now())

    def candidates(self, run_id: str, offset: int, limit: int) -> list[dict[str, Any]]:
        return list(self.db.funnel_scan_candidates.find({'run_id': run_id, 'environment': 'dev'}, {'_id': 0},
                    max_time_ms=15000).sort([('scores.final_rank', DESCENDING), ('security_id', ASCENDING)])
                    .skip(offset).limit(limit))

    def candidate_page(self, run_id: str, offset: int, limit: int, signal: str = 'all',
                       query: str = '', sector: str = '', sort: str = 'rank') -> dict[str, Any]:
        criteria: dict[str, Any] = {'run_id': run_id, 'environment': 'dev'}
        if signal == 'unavailable':
            criteria['status'] = 'unavailable'
        elif signal == 'skip':
            criteria['signal'] = 'skip'
            criteria['status'] = {'$ne': 'unavailable'}
        elif signal != 'all':
            criteria['signal'] = signal
        if sector:
            criteria['sector'] = sector
        if query:
            pattern = re.escape(query)
            criteria['$or'] = [
                {'name': {'$regex': pattern, '$options': 'i'}},
                {'security_id': {'$regex': pattern, '$options': 'i'}},
                {'sector': {'$regex': pattern, '$options': 'i'}},
            ]
        orders = {
            'rank': [('scores.final_rank', DESCENDING), ('security_id', ASCENDING)],
            'score': [('scores.total', DESCENDING), ('security_id', ASCENDING)],
            'probability': [('scores.probability', DESCENDING), ('security_id', ASCENDING)],
            'potential': [('scores.potential', DESCENDING), ('security_id', ASCENDING)],
        }
        order = orders.get(sort, orders['rank'])
        collection = self.db.funnel_scan_candidates
        total = collection.count_documents(criteria, maxTimeMS=15000)
        items = list(collection.find(criteria, {'_id': 0}, max_time_ms=15000)
                     .sort(order).skip(offset).limit(limit))
        return {'total': total, 'items': items, 'summary': self.summary(run_id)}

    def candidate(self, run_id: str, security_id: str) -> dict[str, Any] | None:
        return self.db.funnel_scan_candidates.find_one(
            {'run_id': run_id, 'environment': 'dev', 'security_id': security_id},
            {'_id': 0}, max_time_ms=15000)

    def summary(self, run_id: str) -> dict[str, Any]:
        criteria = {'run_id': run_id, 'environment': 'dev'}
        signals: dict[str, int] = {}
        statuses: dict[str, int] = {}
        sectors: dict[str, int] = {}
        total = 0
        scored_total = 0.0
        scored = 0
        for row in self.db.funnel_scan_candidates.find(
                criteria, {'_id': 0, 'signal': 1, 'status': 1, 'sector': 1, 'scores': 1},
                max_time_ms=15000):
            total += 1
            signal = str(row.get('signal') or 'unknown')
            status = str(row.get('status') or 'unknown')
            signals[signal] = signals.get(signal, 0) + 1
            statuses[status] = statuses.get(status, 0) + 1
            sector = str(row.get('sector') or '-')
            sectors[sector] = sectors.get(sector, 0) + 1
            score = (row.get('scores') or {}).get('total')
            if isinstance(score, (int, float)):
                scored_total += float(score)
                scored += 1
        return {
            'total': total,
            'signals': signals,
            'statuses': statuses,
            'evaluated': statuses.get('evaluated', 0),
            'unavailable': statuses.get('unavailable', 0),
            'average_total_score': round(scored_total / scored, 2) if scored else None,
            'sectors': [{'name': name, 'count': count} for name, count in
                        sorted(sectors.items(), key=lambda item: (-item[1], item[0]))[:40]],
        }

    # ------------------------------------------------------------------ logs
    def append_log(self, run_id: str, level: str, message: str, **fields: Any) -> dict[str, Any]:
        """Append one ordered log line; sequence is per run and unique-indexed."""
        collection = self.db['funnel_scan_logs']
        for _ in range(3):
            last = collection.find_one(
                {'run_id': run_id}, {'sequence': 1}, sort=[('sequence', DESCENDING)],
                max_time_ms=15000) or {}
            document = dict(fields, run_id=run_id, environment='dev', level=str(level),
                            message=str(message), sequence=int(last.get('sequence', 0)) + 1,
                            created_at=now())
            try:
                collection.insert_one(document)
                return {key: value for key, value in document.items() if key != '_id'}
            except DuplicateKeyError:
                continue
        raise RuntimeError('could not allocate funnel log sequence')

    def logs(self, run_id: str, after: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        return list(self.db['funnel_scan_logs'].find(
            {'run_id': run_id, 'sequence': {'$gt': int(after)}}, {'_id': 0},
            max_time_ms=15000).sort('sequence', ASCENDING).limit(max(1, min(int(limit), 1000))))

    def log_latest(self, run_id: str) -> int | None:
        row = self.db['funnel_scan_logs'].find_one(
            {'run_id': run_id}, {'sequence': 1}, sort=[('sequence', DESCENDING)],
            max_time_ms=15000)
        return int(row['sequence']) if row and 'sequence' in row else None
