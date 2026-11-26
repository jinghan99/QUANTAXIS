"""Collect a bounded RAW/QFQ funnel bar snapshot into isolated MongoDB collections.

The shared ``stock_day`` collection is immutable and intentionally rejects
different historical rows. The funnel therefore writes its own
``funnel_bars`` snapshot keyed by ``(snapshot_id, security_id, date,
adjustment)``. Fetching, corporate actions and QFQ calculation reuse the
existing TDX source and QFQ formula instead of duplicating market logic.
"""
from __future__ import annotations

import socket
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psutil
from pymongo import ASCENDING, UpdateOne
from pymongo.errors import DuplicateKeyError

from QUANTAXIS.QAFetch.tdx_daily import (
    CollectionCancelled, SourceError, TdxDailySource,
)
from QUANTAXIS.QASU.collection_repository import TaskConflict, digest, utc_now
from QUANTAXIS.QASU.daily_collection import Evidence, qfq_records

TERMINAL = ('completed', 'partial', 'failed', 'cancelled', 'interrupted')


class FunnelBarRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('funnel bars must use the configured quantaxis database')
        self.db = database

    def initialize(self) -> None:
        self.db.funnel_bars.create_index(
            [('snapshot_id', ASCENDING), ('security_id', ASCENDING),
             ('date', ASCENDING), ('adjustment', ASCENDING)], unique=True)
        self.db.funnel_bars.create_index(
            [('snapshot_id', ASCENDING), ('date', ASCENDING),
             ('adjustment', ASCENDING), ('amount', ASCENDING)])
        self.db.funnel_bars.create_index(
            [('snapshot_id', ASCENDING), ('date', ASCENDING),
             ('adjustment', ASCENDING), ('amount', -1),
             ('security_id', ASCENDING), ('market', ASCENDING),
             ('code', ASCENDING)], name='funnel_universe_cover_v1')
        self.db.funnel_bars.create_index(
            [('snapshot_id', ASCENDING), ('security_id', ASCENDING),
             ('adjustment', ASCENDING), ('date', ASCENDING)])
        self.db.funnel_bar_snapshots.create_index([('as_of_date', ASCENDING)])
        self.db.funnel_bar_tasks.create_index(
            'active_key', unique=True,
            partialFilterExpression={'active_key': {'$exists': True}})
        self.db.funnel_bar_tasks.create_index([('created_at', -1)])
        self.db.funnel_bar_task_items.create_index(
            [('task_id', ASCENDING), ('security_id', ASCENDING)], unique=True)

    def create(self, task: dict[str, Any]) -> None:
        try:
            self.db.funnel_bar_tasks.insert_one(
                dict(task, active_key='funnel_bar_collection'))
        except DuplicateKeyError as exc:
            raise TaskConflict(
                '已有漏斗行情采集任务在运行，本次未启动重复任务；请等待当前任务结束后再试') from exc

    def task(self, task_id: str) -> dict[str, Any] | None:
        return self.db.funnel_bar_tasks.find_one({'_id': task_id}, max_time_ms=15000)

    def update(self, task_id: str, **fields: Any) -> None:
        fields['updated_at'] = utc_now()
        self.db.funnel_bar_tasks.update_one({'_id': task_id}, {'$set': fields})

    def finish(self, task_id: str, status: str, **fields: Any) -> None:
        if status not in TERMINAL:
            raise ValueError('invalid terminal status')
        fields.update(status=status, finished_at=utc_now(), updated_at=utc_now())
        self.db.funnel_bar_tasks.update_one(
            {'_id': task_id}, {'$set': fields, '$unset': {'active_key': ''}})

    def cancel(self, task_id: str) -> dict[str, Any] | None:
        self.db.funnel_bar_tasks.update_one(
            {'_id': task_id, 'status': {'$nin': list(TERMINAL)}},
            {'$set': {'cancel_requested': True, 'updated_at': utc_now()}})
        return self.task(task_id)

    def cancelled(self, task_id: str) -> bool:
        task = self.db.funnel_bar_tasks.find_one(
            {'_id': task_id}, {'cancel_requested': 1}, max_time_ms=15000)
        return bool(task and task.get('cancel_requested'))

    def item(self, task_id: str, security_id: str, **fields: Any) -> None:
        key = {'task_id': task_id, 'security_id': security_id}
        self.db.funnel_bar_task_items.update_one(
            key, {'$set': dict(fields, updated_at=utc_now())}, upsert=True)

    def save_bars(self, snapshot_id: str, rows: list[dict[str, Any]],
                  adjustment: str) -> dict[str, int]:
        inserted = skipped = 0
        for offset in range(0, len(rows), 500):
            batch = rows[offset:offset + 500]
            operations, keys = [], []
            for row in batch:
                key = {'snapshot_id': snapshot_id,
                       'security_id': row['security_id'],
                       'date': row['date'], 'adjustment': adjustment}
                keys.append(key)
                operations.append(UpdateOne(key, {'$setOnInsert': row}, upsert=True))
            try:
                result = self.db.funnel_bars.bulk_write(operations, ordered=False)
                inserted += result.upserted_count
                skipped += len(batch) - result.upserted_count
            except TypeError as exc:
                # mongomock's bulk_write is incompatible with some pymongo
                # versions. Production always takes the bulk path.
                if 'sort' not in str(exc):
                    raise
                existing_before = self.db.funnel_bars.count_documents(
                    {'$or': keys}, maxTimeMS=15000)
                for operation in operations:
                    self.db.funnel_bars.update_one(
                        operation._filter, operation._doc, upsert=True)
                inserted += len(batch) - existing_before
                skipped += existing_before
            if skipped:
                existing = list(self.db.funnel_bars.find(
                    {'$or': keys},
                    {'_id': 0, 'security_id': 1, 'date': 1, 'adjustment': 1,
                     'content_hash': 1}, max_time_ms=15000))
                by_key = {(row['security_id'], row['date'], row['adjustment']):
                          row for row in existing}
                for row in batch:
                    found = by_key.get((row['security_id'], row['date'], adjustment))
                    if found is not None and found.get('content_hash') != row.get(
                            'content_hash'):
                        raise TaskConflict(
                            'funnel_bars: conflicting content hash; existing data retained.')
        return {'inserted': inserted, 'skipped': skipped, 'verified': len(rows)}

    def verify_window(self, snapshot_id: str, security_id: str,
                      adjustment: str, expected_dates: list[str]) -> int:
        """Verify count and first/last date without fetching every row."""
        query = {'snapshot_id': snapshot_id, 'security_id': security_id,
                 'adjustment': adjustment}
        count = self.db.funnel_bars.count_documents(query, maxTimeMS=15000)
        if count != len(expected_dates):
            raise TaskConflict(
                f'funnel_bars: count mismatch {count} != {len(expected_dates)}')
        first = self.db.funnel_bars.find_one(
            query, {'_id': 0, 'date': 1}, sort=[('date', 1)], max_time_ms=15000)
        last = self.db.funnel_bars.find_one(
            query, {'_id': 0, 'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        if (not first or first.get('date') != expected_dates[0]
                or not last or last.get('date') != expected_dates[-1]):
            raise TaskConflict('funnel_bars: first/last date mismatch')
        return count

    def read_window(self, snapshot_id: str, security_id: str,
                    adjustment: str, limit: int = 400) -> list[dict[str, Any]]:
        return list(self.db.funnel_bars.find(
            {'snapshot_id': snapshot_id, 'security_id': security_id,
             'adjustment': adjustment}, {'_id': 0}, max_time_ms=15000)
            .sort('date', 1).limit(limit))

    def save_snapshot(self, snapshot_id: str, **fields: Any) -> dict[str, Any]:
        now = utc_now()
        self.db.funnel_bar_snapshots.replace_one(
            {'_id': snapshot_id},
            {'_id': snapshot_id, **fields, 'updated_at': now}, upsert=True)
        return self.db.funnel_bar_snapshots.find_one({'_id': snapshot_id})


class FunnelBarManager:
    def __init__(self, repository: FunnelBarRepository, evidence_root: Path,
                 environment: str = 'dev', source_factory=TdxDailySource,
                 workers: int = 8, record_successes: bool = False):
        self.repository = repository
        self.evidence_root = Path(evidence_root)
        self.environment = environment
        self.source_factory = source_factory
        self.workers = max(1, min(int(workers), 16))
        self.record_successes = bool(record_successes)
        self.worker = ThreadPoolExecutor(max_workers=1,
                                         thread_name_prefix='qa-funnel-bars')
        self.futures: dict[str, Any] = {}
        self.lock = threading.Lock()

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError('payload must be an object')
        start = str(payload.get('start_date') or '')
        end = str(payload.get('end_date') or '')
        try:
            start_date = date.fromisoformat(start)
            end_date = date.fromisoformat(end)
        except ValueError as exc:
            raise ValueError('start_date/end_date must be YYYY-MM-DD') from exc
        if start_date > end_date:
            raise ValueError('start_date must be <= end_date')
        securities = payload.get('securities')
        if not isinstance(securities, list) or not 1 <= len(securities) <= 10000:
            raise ValueError('securities must contain 1..10000 identities')
        if len(set(securities)) != len(securities):
            raise ValueError('securities must not contain duplicates')
        task_id = uuid.uuid4().hex
        task = {
            '_id': task_id, 'task_id': task_id, 'status': 'queued',
            'phase': 'queued', 'parameters': {
                'start_date': start, 'end_date': end,
                'securities': sorted(securities)},
            'created_at': utc_now(), 'updated_at': utc_now(),
            'environment': self.environment, 'owner_host': socket.gethostname(),
            'owner_pid': psutil.Process().pid,
            'cancel_requested': False, 'processed': 0, 'total': len(securities),
            'succeeded': 0, 'failed': 0, 'source': 'TDX',
            'evidence_directory': str(self.evidence_root / task_id),
        }
        self.repository.create(task)
        future = self.worker.submit(self.run, task)
        with self.lock:
            self.futures[task_id] = future
        future.add_done_callback(lambda _: self._forget(task_id))
        return self.repository.task(task_id)

    def _forget(self, task_id: str) -> None:
        with self.lock:
            self.futures.pop(task_id, None)

    def run(self, task: dict[str, Any]) -> None:
        task_id = task['task_id']
        params = task['parameters']
        snapshot_id = task_id
        evidence = None
        counters = {'processed': 0, 'succeeded': 0, 'failed': 0}
        counters_lock = threading.Lock()
        first_dates, last_dates = [], []
        evidence_lock = threading.Lock()
        thread_local = threading.local()

        def cancelled() -> bool:
            return self.repository.cancelled(task_id)

        def record(*args, **kwargs) -> None:
            if not self.record_successes and kwargs.get('error') is None:
                return
            with evidence_lock:
                evidence(*args, **kwargs)

        def get_source():
            if not hasattr(thread_local, 'source'):
                thread_local.source = self.source_factory(record, cancelled)
            return thread_local.source

        def process(security: dict[str, Any]) -> None:
            security_id = security['security_id']
            source = get_source()
            try:
                source.check_cancelled()
                self.repository.item(task_id, security_id, status='running',
                                     phase='download')
                bars, actions, endpoint = source.fetch(
                    security, params['start_date'], params['end_date'])
                source.check_cancelled()
                metadata = dict(source='TDX', endpoint=endpoint,
                                fetched_at=utc_now(), run_id=snapshot_id)
                raw_rows = []
                for bar in bars:
                    row = dict(bar, **metadata, snapshot_id=snapshot_id,
                               adjustment='raw',
                               units={'price': 'CNY', 'vol': '100-share lots',
                                      'amount': 'CNY'})
                    row['content_hash'] = digest(row)
                    raw_rows.append(row)
                raw_result = self.repository.save_bars(snapshot_id, raw_rows, 'raw')
                qfq = qfq_records(bars, actions, params['end_date'], snapshot_id)
                qfq_rows = [dict(row, **metadata) for row in qfq]
                qfq_result = self.repository.save_bars(snapshot_id, qfq_rows, 'qfq')
                expected_dates = [bar['date'] for bar in bars]
                self.repository.verify_window(snapshot_id, security_id, 'raw',
                                              expected_dates)
                self.repository.verify_window(snapshot_id, security_id, 'qfq',
                                              expected_dates)
                with counters_lock:
                    first_dates.append(bars[0]['date'])
                    last_dates.append(bars[-1]['date'])
                self.repository.item(
                    task_id, security_id, status='completed', phase='readback',
                    raw=raw_result, qfq=qfq_result, endpoint=endpoint,
                    rows=len(bars), first_date=bars[0]['date'],
                    last_date=bars[-1]['date'], validation_status='passed',
                    anchor=qfq[-1]['anchor'], algorithm=qfq[-1]['algorithm'])
                with counters_lock:
                    counters['succeeded'] += 1
            except CollectionCancelled:
                self.repository.item(task_id, security_id, status='cancelled')
            except Exception as exc:
                with counters_lock:
                    counters['failed'] += 1
                with evidence_lock:
                    evidence('security_failure', {'security_id': security_id},
                             error={'type': type(exc).__name__,
                                    'message': str(exc),
                                    'traceback': traceback.format_exc()})
                self.repository.item(
                    task_id, security_id, status='failed',
                    validation_status='failed', error_type=type(exc).__name__,
                    error=str(exc))
            finally:
                with counters_lock:
                    counters['processed'] += 1
                    processed = counters['processed']
                    succeeded = counters['succeeded']
                    failed = counters['failed']
                self.repository.update(
                    task_id, processed=processed, succeeded=succeeded,
                    failed=failed, current_security=security_id)
                if processed % 25 == 0:
                    with evidence_lock:
                        evidence.receipt(self.repository.task(task_id))

        try:
            evidence = Evidence(self.evidence_root, task_id)
            evidence.receipt(task)
            self.repository.update(task_id, status='running', phase='preflight')
            securities = []
            for security_id in params['securities']:
                market, code = security_id.split(':')
                securities.append({
                    'security_id': security_id, 'market': market, 'code': code,
                    'protocol_market': {'SH': 1, 'SZ': 0, 'BJ': 2}.get(market)})
            self.repository.update(task_id, phase='download',
                                   workers=self.workers)
            with ThreadPoolExecutor(max_workers=self.workers,
                                    thread_name_prefix='qa-funnel-bars-w') as pool:
                futures = [pool.submit(process, security) for security in securities]
                for future in futures:
                    future.result()
            if cancelled():
                self.repository.finish(
                    task_id, 'cancelled', phase='cancelled',
                    processed=counters['processed'],
                    succeeded=counters['succeeded'], failed=counters['failed'])
                return
            if not counters['succeeded']:
                status = 'failed'
            elif counters['failed']:
                status = 'partial'
            else:
                status = 'completed'
            self.repository.save_snapshot(
                snapshot_id, as_of_date=params['end_date'],
                start_date=params['start_date'], end_date=params['end_date'],
                first_date=min(first_dates) if first_dates else None,
                last_date=max(last_dates) if last_dates else None,
                security_count=counters['succeeded'],
                failed_count=counters['failed'],
                source='TDX', environment=self.environment, status=status,
                created_at=utc_now(),
                algorithm='QUANTAXIS._QA_data_stock_to_fq:qfq:v1')
            self.repository.finish(
                task_id, status, phase='finished',
                processed=counters['processed'],
                succeeded=counters['succeeded'], failed=counters['failed'],
                snapshot_id=snapshot_id,
                validation_status=('passed' if counters['succeeded']
                                   and not counters['failed'] else 'failed'),
                reasons=['Funnel bar snapshot is isolated from shared stock_day.',
                         'Trading-calendar/listing/suspension coverage is not '
                         'independently verified.'])
        except CollectionCancelled:
            self.repository.finish(task_id, 'cancelled', phase='cancelled',
                                   processed=counters['processed'],
                                   succeeded=counters['succeeded'],
                                   failed=counters['failed'])
        except Exception as exc:
            if evidence:
                with evidence_lock:
                    evidence('task_failure', {}, error={
                        'type': type(exc).__name__, 'message': str(exc),
                        'traceback': traceback.format_exc()})
            self.repository.finish(
                task_id, 'failed', phase='failed',
                error_type=type(exc).__name__, error=str(exc),
                processed=counters['processed'],
                succeeded=counters['succeeded'], failed=counters['failed'])
        finally:
            if evidence:
                with evidence_lock:
                    evidence.receipt(self.repository.task(task_id))

    def close(self) -> None:
        with self.lock:
            task_ids = list(self.futures)
        for task_id in task_ids:
            self.repository.cancel(task_id)
        self.worker.shutdown(wait=True)
