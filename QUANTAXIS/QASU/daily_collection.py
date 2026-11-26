"""Auditable collection lifecycle; handlers contain no market-data logic."""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import re
import socket
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psutil

from QUANTAXIS.QAFetch.tdx_daily import (CollectionCancelled, NoDataInWindow, PERIODS,
                                         SourceError, TdxDailySource, SHANGHAI)
from QUANTAXIS.QASU.collection_repository import TERMINAL, TaskConflict, digest, utc_now
from QUANTAXIS.QASU.qfq_canonical import CanonicalQFQRepository

ALGORITHM = 'QUANTAXIS._QA_data_stock_to_fq:qfq:v3-last-real-bar'
IDENTITY = re.compile(r'^(SH|SZ|BJ):[0-9]{6}$')
LOGGER = logging.getLogger(__name__)

# period -> (collection, immutable key fields, storage granularity)
PERIOD_STORAGE = {
    'day': ('stock_day', ['market', 'code', 'date'], 'date'),
    'week': ('stock_week', ['market', 'code', 'date'], 'date'),
    '60min': ('stock_min', ['market', 'code', 'type', 'datetime'], 'datetime'),
    '30min': ('stock_min', ['market', 'code', 'type', 'datetime'], 'datetime'),
    '15min': ('stock_min', ['market', 'code', 'type', 'datetime'], 'datetime'),
    '5min': ('stock_min', ['market', 'code', 'type', 'datetime'], 'datetime'),
    '1min': ('stock_min', ['market', 'code', 'type', 'datetime'], 'datetime'),
}


def resolve_all_scope(requested, available_ids):
    """Intersect collected identities with the current source list.

    ``stock_list`` retains delisted/renamed codes that the current TDX snapshot
    no longer serves. Identities absent from the current source list are reported
    and skipped instead of aborting the whole batch; this applies to both
    ``scope=all`` and explicit security lists, so a single unsupported identity
    does not block collection of the remaining available ones.
    """
    requested = list(dict.fromkeys(requested))
    available_set = set(available_ids)
    available = sorted(set(requested) & available_set)
    missing = sorted(set(requested) - available_set)
    return available, missing


def validate_request(payload, today=None, now=None):
    if not isinstance(payload, dict):
        raise ValueError('JSON body must be an object.')
    unknown = set(payload) - {'start_date', 'end_date', 'securities', 'mode',
                              'resume_from', 'source_mode', 'period', 'scope'}
    if unknown:
        raise ValueError('Unknown request fields: ' + ', '.join(sorted(unknown)))
    period = payload.get('period', 'day')
    if period not in PERIODS:
        raise ValueError('period must be one of: ' + ', '.join(sorted(PERIODS)))
    current = now or datetime.now(SHANGHAI)
    intraday = PERIODS[period]['granularity'] == 'datetime'
    if intraday:
        # Intraday bars are closed on their own schedule: today's 10:30 bar is
        # complete at 10:30 even though today's daily bar is not. Incomplete bars
        # are filtered by the source normalizer, not by rejecting the whole day.
        limit = current.date()
        limit_label = 'today (Asia/Shanghai); incomplete bars are excluded'
    else:
        limit = today or (current.date() if current.hour >= 15
                          else current.date() - timedelta(days=1))
        while limit.weekday() >= 5:
            limit -= timedelta(days=1)
        limit_label = 'latest potentially closed day'
    start, end = payload.get('start_date', '2026-01-01'), payload.get('end_date', limit.isoformat())
    for value in (start, end):
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('Dates must be YYYY-MM-DD.')
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last or last > limit or (last - first).days > 3660:
        raise ValueError(f'Require start <= end <= {limit_label} and window <= 3660 days.')
    scope = payload.get('scope')
    if scope is not None and scope not in ('all', 'specified'):
        raise ValueError('scope must be all or specified.')
    securities = payload.get('securities')
    if scope == 'all':
        # The server resolves the collected universe. Sending thousands of
        # identities from the browser is explicit scope leakage and is rejected.
        if securities is not None:
            raise ValueError('scope=all derives the security list server-side; omit securities.')
        securities = None
    elif scope == 'specified' and securities is None:
        raise ValueError('scope=specified requires an explicit securities list.')
    if securities is not None:
        if not isinstance(securities, list) or not 1 <= len(securities) <= 10000:
            raise ValueError('securities must contain 1..10000 explicit market:code identities.')
        if any(not isinstance(s, str) or not IDENTITY.fullmatch(s) for s in securities):
            raise ValueError('Use identities such as SH:600000, SZ:000001, BJ:920002; no bare codes.')
        if len(set(securities)) != len(securities):
            raise ValueError('Duplicate securities are not accepted.')
        securities = sorted(securities)
    mode = payload.get('mode', 'full')
    if mode not in ('full', 'incremental'):
        raise ValueError('Only full/incremental supported.')
    source_mode = payload.get('source_mode', 'tdx_protocol')
    if source_mode not in ('tdx_protocol', 'tdx_archive'):
        raise ValueError('source_mode must be tdx_protocol or tdx_archive.')
    if source_mode == 'tdx_archive' and period != 'day':
        raise ValueError('tdx_archive only provides daily bars; use tdx_protocol for other periods.')
    result = dict(start_date=start, end_date=end, securities=securities, mode=mode)
    if 'period' in payload:
        result['period'] = period
    if 'source_mode' in payload:
        result['source_mode'] = source_mode
    if 'scope' in payload:
        result['scope'] = scope
    return result


class Evidence:
    def __init__(self, root: Path, task_id: str):
        self.folder = root / task_id
        self.folder.mkdir(parents=True, exist_ok=False)
        self.sequence = 0

    def __call__(self, operation, parameters, response=None, error=None):
        self.sequence += 1
        filename = self.folder / f'{self.sequence:06d}-{operation}.json.gz'
        record = dict(operation=operation, parameters=parameters, fetched_at=utc_now(), source='TDX',
                      response=response, error=error)
        encoded = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        with gzip.open(filename, 'wb') as stream:
            stream.write(encoded)
        with (self.folder / 'manifest.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'file': filename.name, 'sha256': hashlib.sha256(encoded).hexdigest(),
                                     'operation': operation, 'error': error}, ensure_ascii=False) + '\n')

    def receipt(self, data):
        temporary = self.folder / f'receipt.{uuid.uuid4().hex}.json.tmp'
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
        with temporary.open('x', encoding='utf-8') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                temporary.replace(self.folder / 'receipt.json')
                return
            except PermissionError as exc:
                if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 7:
                    raise
                LOGGER.warning('Receipt replace retry task=%s attempt=%s winerror=%s',
                               self.folder.name, attempt + 1, exc.winerror)
                time.sleep(min(0.05 * 2 ** attempt, 1.0))


def corporate_action_records(actions, metadata):
    """Build stable xdxr records when TDX repeats a (date, category) pair.

    TDX can return two distinct rows for the same date/category (for example a
    share-capital change reported twice with different values). The legacy
    event id only covered (security_id, date, category), so those rows collided
    and the whole security failed. Keep the legacy id for the first content hash
    of each group (backward compatible with already stored rows) and use the
    content hash for the remaining distinct rows. Identical duplicate rows are
    collapsed.
    """
    groups = {}
    for action in actions:
        base = digest({key: action[key] for key in ('security_id', 'date', 'category')})
        groups.setdefault(base, {})[digest(action)] = action
    records, used = [], set()
    for base in sorted(groups):
        for index, content in enumerate(sorted(groups[base])):
            event_id = base if index == 0 else content
            if event_id in used:
                continue
            used.add(event_id)
            action = groups[base][content]
            records.append(dict(action, event_id=event_id, content_hash=content, **metadata))
    return records


def qfq_records(bars, actions, anchor, snapshot_id):
    """Reuse QA's formula after validating inputs it otherwise silently fills."""
    from QUANTAXIS.QAData.qfq import build_qfq_rows
    try:
        return build_qfq_rows(bars, actions, anchor, snapshot_id, ALGORITHM,
                              requested_end_date=anchor)
    except ValueError as exc:
        raise SourceError(str(exc)) from exc


class DailyCollectionManager:
    def __init__(self, repository, evidence_root: Path, environment='dev', source_factory=TdxDailySource):
        self.repository, self.evidence_root = repository, Path(evidence_root)
        self.environment, self.source_factory = environment, source_factory
        database = getattr(repository, 'db', None)
        self.canonical = (CanonicalQFQRepository(database, environment=environment)
                          if database is not None else None)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='qa-collection')
        self.http_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='qa-collection-http')
        self.futures, self.lock = {}, threading.Lock()

    @staticmethod
    def _owner_alive(pid, started) -> bool:
        if not isinstance(pid, int) or pid <= 0:
            return False
        try:
            process = psutil.Process(pid)
            if started is not None:
                return abs(process.create_time() - float(started)) < 1.0
            return process.is_running()
        except (psutil.NoSuchProcess, psutil.AccessDenied, TypeError, ValueError):
            return False

    def recover_orphans(self, auto_repair: bool = False, recent_hours: int = 48,
                        repair_limit: int = 3):
        """Mark interrupted tasks left by a dead backend process and free active keys.

        Collection tasks are persisted with an owner PID. A backend restart must
        not leave ``running``/``queued`` documents holding ``active_key`` forever,
        because that blocks every later collection of the same period. Recent
        interrupted tasks are optionally repaired from their completed items so a
        restart does not discard already collected securities.
        """
        db = getattr(self.repository, 'db', None)
        if db is None:
            return {'status': 'unavailable', 'reason': 'repository has no MongoDB handle'}
        host = socket.gethostname()
        tasks = list(db.market_data_tasks.find(
            {'environment': self.environment,
             'status': {'$in': ['queued', 'running', 'saving']}},
            {'_id': 1, 'task_id': 1, 'status': 1, 'owner_host': 1,
             'owner_pid': 1, 'owner_process_started': 1, 'updated_at': 1,
             'created_at': 1, 'parameters': 1, 'cancel_requested': 1,
             'repair_of': 1, 'repair_depth': 1},
            max_time_ms=15000))
        recovered, skipped, failed, repairs = [], [], [], []
        recovered_tasks = []
        for task in tasks:
            task_id = task.get('task_id') or task.get('_id')
            owner_host = task.get('owner_host')
            if owner_host not in (None, host):
                skipped.append({'task_id': task_id, 'reason': 'owner host is different'})
                continue
            if self._owner_alive(task.get('owner_pid'), task.get('owner_process_started')):
                skipped.append({'task_id': task_id, 'reason': 'owner process is still alive'})
                continue
            try:
                self.repository.fail_running(task_id)
                self.repository.finish(
                    task_id, 'interrupted', phase='interrupted',
                    error='Orphaned task recovered at startup: owner process is no longer alive.',
                    reasons=['owner process ended before a terminal state; evidence and items retained'])
                recovered.append(task_id)
                recovered_tasks.append(task)
                LOGGER.warning('Recovered orphaned collection task=%s status=%s',
                               task_id, task.get('status'))
            except Exception as exc:
                failed.append({'task_id': task_id, 'error': f'{type(exc).__name__}: {exc}'})
                LOGGER.exception('Could not recover orphaned collection task=%s', task_id)
        if auto_repair and recovered_tasks:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(recent_hours)))
            priority = {'day': 0, '60min': 1, 'week': 2}
            ordered = sorted(
                recovered_tasks,
                key=lambda task: priority.get(
                    (task.get('parameters') or {}).get('period', 'day'), 9))
            for task in ordered[:max(0, int(repair_limit))]:
                task_id = task.get('task_id') or task.get('_id')
                if task.get('cancel_requested') or int(task.get('repair_depth') or 0) >= 3:
                    continue
                try:
                    created = datetime.fromisoformat(str(task.get('created_at')))
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    if created < cutoff:
                        continue
                    repaired = self.repair(task_id)
                    if repaired:
                        repairs.append({'parent': task_id, 'child': repaired['task_id']})
                        LOGGER.warning('Auto-repair queued child=%s parent=%s',
                                       repaired['task_id'], task_id)
                except TaskConflict as exc:
                    LOGGER.warning('Auto-repair skipped parent=%s: %s', task_id, exc)
                except Exception:
                    LOGGER.exception('Auto-repair failed parent=%s', task_id)
        return {'status': 'completed' if not failed else 'partial',
                'checked': len(tasks), 'recovered': recovered,
                'skipped': skipped, 'failed': failed, 'repairs': repairs}

    def submit(self, payload, repair_of=None, repair_depth=0):
        parent_id = payload.get('resume_from') if isinstance(payload, dict) else None
        if parent_id:
            if not isinstance(parent_id, str) or not re.fullmatch('[0-9a-f]{32}', parent_id):
                raise ValueError('Invalid resume_from task ID.')
            parent = self.repository.task(parent_id)
            if not parent:
                raise ValueError('Parent task does not exist.')
            if parent['status'] not in ('partial', 'failed', 'cancelled', 'interrupted'):
                raise TaskConflict('Only partial/failed/cancelled/interrupted tasks can be resumed.')
            if set(payload) == {'resume_from'}:
                payload = dict(parent['parameters'], resume_from=parent_id)
            params = validate_request(payload)
            if params != parent['parameters']:
                raise ValueError('Resume parameters must match the parent task.')
        else:
            params = validate_request(payload)
        task_id = uuid.uuid4().hex
        task = dict(_id=task_id, task_id=task_id, status='queued', phase='queued', parameters=params,
                    created_at=utc_now(), updated_at=utc_now(), environment=self.environment,
                    owner_host=socket.gethostname(), owner_pid=os.getpid(),
                    owner_process_started=psutil.Process().create_time(), resume_from=parent_id,
                    repair_of=repair_of, repair_depth=int(repair_depth or 0),
                    cancel_requested=False, processed=0, total=0, succeeded=0, failed=0,
                    source='TDX', evidence_directory=str(self.evidence_root / task_id))
        self.repository.create(task)
        try:
            future = self.worker.submit(self.run, task)
        except Exception:
            self.repository.finish(task_id, 'failed', error='Worker could not be started.')
            raise
        with self.lock:
            self.futures[task_id] = future
        future.add_done_callback(lambda done: self._forget(task_id))
        return self.repository.task(task_id)

    def _forget(self, task_id):
        with self.lock:
            self.futures.pop(task_id, None)

    @staticmethod
    def _safe_check_cancelled(source):
        """A transient Mongo read must not abort the whole collection task."""
        try:
            source.check_cancelled()
        except CollectionCancelled:
            raise
        except Exception as exc:
            LOGGER.warning('Cancel check skipped after %s: %s', type(exc).__name__, exc)

    @staticmethod
    def _window_query(security, start, end, period):
        """Mongo criteria for the requested period window of one security."""
        query = {'market': security['market'], 'code': security['code'],
                 'date': {'$gte': start, '$lte': end}}
        if period in ('60min', '30min', '15min', '5min', '1min'):
            query['type'] = PERIODS[period]['type']
        return query

    def _evidence_universe(self, task_id):
        """Recover the full selected universe written to the task evidence."""
        best = []
        for path in sorted((self.evidence_root / task_id).glob('*-universe.json.gz')):
            try:
                with gzip.open(path, 'rt', encoding='utf-8') as stream:
                    payload = json.load(stream)
                securities = (payload.get('response') or {}).get('securities') or []
            except (OSError, ValueError):
                continue
            identities = sorted({row.get('security_id') for row in securities
                                 if isinstance(row, dict) and IDENTITY.fullmatch(str(row.get('security_id')))})
            if len(identities) > len(best):
                best = identities
        return best

    def cancel(self, task_id):
        queued = self.repository.task(task_id)
        if queued and queued.get('status') == 'queued':
            # A queued task may wait hours behind a full-market run. Finish it
            # immediately so its active_key does not block the same period's
            # next scheduled collection; the worker will no-op if it ever runs.
            self.repository.cancel(task_id)
            self.repository.finish(
                task_id, 'cancelled', phase='cancelled',
                error='Cancelled while queued; no security was processed.',
                processed=0, succeeded=0, failed=0)
            return self.repository.task(task_id)
        task = self.repository.cancel(task_id)
        if task and task['status'] not in TERMINAL and task['owner_host'] == socket.gethostname():
            try:
                owner_alive = abs(psutil.Process(task['owner_pid']).create_time() - task['owner_process_started']) < 0.01
            except psutil.NoSuchProcess:
                owner_alive = False
            if not owner_alive:
                self.repository.finish(task_id, 'interrupted', error='Explicit cancellation confirmed dead owner; evidence retained.')
                task = self.repository.task(task_id)
        return task

    def run(self, task):
        task_id, params = task['task_id'], task['parameters']
        evidence, succeeded, failed, processed = None, 0, 0, 0
        unavailable = 0
        failed_securities = []
        unavailable_securities = []
        canonical_failures = []
        reconciled_securities = []
        source = None
        try:
            evidence = Evidence(self.evidence_root, task_id)
            evidence.receipt(task)
            self.repository.update(task_id, status='running', phase='preflight')
            if params.get('source_mode', 'tdx_protocol') == 'tdx_archive':
                from QUANTAXIS.QAFetch.tdx_archive_daily import TdxArchiveDailySource
                source = TdxArchiveDailySource(evidence, lambda: self.repository.cancelled(task_id),
                    self.evidence_root.parent / 'tdx-archives', params['start_date'], params['end_date'],
                    progress=lambda **fields: self.repository.update(task_id, **fields))
            else:
                source = self.source_factory(evidence, lambda: self.repository.cancelled(task_id))
            universe, coverage = source.universe()
            evidence('universe', {}, response={'securities': universe, 'coverage': coverage})
            self.repository.update(task_id, coverage=coverage)
            by_id = {row['security_id']: row for row in universe}
            scope_missing = []
            if params.get('scope') == 'all':
                # Resolve the browser's "all collected securities" scope on the
                # server so the request body stays O(1) instead of O(N).
                requested = self.repository.security_ids()
                if not requested:
                    self.repository.finish(
                        task_id, 'unsupported', phase='preflight',
                        reasons=['No collected securities in stock_list; run a specified collection first.'],
                        validation_status='not_run', market_data_writes=0)
                    return
                available, scope_missing = resolve_all_scope(requested, by_id)
                if not available:
                    self.repository.finish(
                        task_id, 'unsupported', phase='preflight',
                        reasons=['No collected identities are present in the current TDX list.'],
                        validation_status='not_run', market_data_writes=0)
                    return
                if scope_missing:
                    self.repository.update(
                        task_id, unavailable_scope_count=len(scope_missing),
                        unavailable_scope=scope_missing[:200])
                selected = [by_id[sid] for sid in available]
            elif params['securities'] is None:
                reasons = []
                if not coverage['market_counts']['BJ']:
                    reasons.append('TDX snapshot contains no verified BJ:920 securities.')
                if coverage['historical_membership'] != 'verified':
                    reasons.append('TDX current list cannot verify 2026 delisted/renamed/historical membership.')
                if coverage['calendar_coverage'] != 'verified':
                    reasons.append('Trading-calendar/listing/suspension coverage is not independently verified.')
                if reasons:
                    self.repository.finish(task_id, 'unsupported', phase='preflight', reasons=reasons,
                                           validation_status='not_run', market_data_writes=0)
                    return
                selected = universe
            else:
                available, scope_missing = resolve_all_scope(params['securities'], by_id)
                if not available:
                    self.repository.finish(task_id, 'unsupported', phase='preflight',
                        reasons=['No requested identities are present in the current TDX list: ' +
                                 ', '.join(scope_missing)],
                        validation_status='not_run', market_data_writes=0)
                    return
                if scope_missing:
                    self.repository.update(
                        task_id, unavailable_scope_count=len(scope_missing),
                        unavailable_scope=scope_missing[:200])
                selected = [by_id[sid] for sid in available]
            period = params.get('period', 'day')
            collection, key_fields, granularity = PERIOD_STORAGE[period]
            self.repository.update(task_id, total=len(selected), phase='download')
            for security in selected:
                self._safe_check_cancelled(source)
                self.repository.item(task_id, security, status='running', phase='download')
                try:
                    if hasattr(source, 'fetch_period'):
                        bars, actions, endpoint, period_coverage = source.fetch_period(
                            security, params['start_date'], params['end_date'], period)
                    else:  # archive source is daily-only
                        bars, actions, endpoint = source.fetch(
                            security, params['start_date'], params['end_date'])
                        period_coverage = 'full'
                    self._safe_check_cancelled(source)
                    self.repository.save_security(security, task_id)
                    metadata = dict(task_id=task_id, source='TDX', endpoint=endpoint, fetched_at=utc_now())
                    volume_unit = ('shares' if PERIODS[period]['granularity'] == 'datetime'
                                   else '100-share lots')
                    raw_records = [dict(bar, content_hash=digest(bar), adjustment='raw',
                        units={'price': 'CNY', 'vol': volume_unit, 'amount': 'CNY'}, **metadata) for bar in bars]
                    window = self._window_query(security, params['start_date'], params['end_date'], period)
                    reconciled = None
                    if params['mode'] == 'full':
                        # Full means overwrite: replace the requested window with
                        # the fetched bars and remove stale rows from prior runs.
                        raw_result = self.repository.replace_window(
                            collection, raw_records, key_fields, window, task_id)
                    else:
                        try:
                            raw_result = self.repository.insert_immutable(collection, raw_records, key_fields)
                        except TaskConflict as exc:
                            # A stored row differs from the fresh source response
                            # (older document shape or a source revision). Waiting
                            # for a second repair pass leaves this security stale
                            # for hours, so replace only this security/window and
                            # record that the rows were reconciled.
                            raw_result = self.repository.replace_window(
                                collection, raw_records, key_fields, window, task_id)
                            reconciled = {'reason': str(exc),
                                          'inserted': raw_result['inserted'],
                                          'deleted': raw_result['deleted']}
                            evidence('security_reconciled',
                                     {'security_id': security['security_id']},
                                     response=reconciled)
                            reconciled_securities.append(security['security_id'])
                    self.repository.item(task_id, security, raw=raw_result, reconciled=reconciled,
                                         phase='corporate_actions' if period == 'day' else 'readback')
                    event_result, qfq_result, canonical_result = {}, {}, {}
                    if period == 'day':
                        self._safe_check_cancelled(source)
                        event_records = corporate_action_records(actions, metadata)
                        event_result = self.repository.insert_immutable('stock_xdxr', event_records, ['security_id', 'event_id'])
                        self.repository.item(task_id, security, actions=event_result, phase='qfq')
                        self._safe_check_cancelled(source)
                        qfq = qfq_records(bars, actions, params['end_date'], task_id)
                        qfq_result = self.repository.insert_immutable('stock_day_qfq', [dict(row, **metadata) for row in qfq],
                            ['snapshot_id', 'market', 'code', 'date'])
                        actual = self.repository.read_window('stock_day', security, params['start_date'], params['end_date'])
                        adjusted = self.repository.read_window('stock_day_qfq', security, params['start_date'], params['end_date'], task_id)
                        if [r['date'] for r in actual] != [r['date'] for r in bars] or len(adjusted) != len(bars):
                            raise SourceError('Persisted window/date-set readback failed.')
                        anchor = qfq[-1]['anchor']
                        date_set = [b['date'] for b in bars]
                        try:
                            if self.canonical is None:
                                canonical_result = {
                                    'status': 'skipped',
                                    'security_id': security['security_id'],
                                    'reason': 'canonical repository is not attached to this manager'}
                            else:
                                canonical_result = self.canonical.sync(
                                    security['security_id'], run_id=task_id,
                                    force_rebuild=params['mode'] == 'full' or reconciled is not None)
                        except Exception as exc:
                            canonical_result = {'status': 'failed', 'security_id': security['security_id'],
                                                'error_type': type(exc).__name__, 'error': str(exc)}
                            canonical_failures.append(canonical_result)
                    else:
                        stored = self.repository.read_period_window(
                            collection, security, period, params['start_date'], params['end_date'])
                        stored_keys = sorted(tuple(row[field] for field in key_fields) for row in stored)
                        expected_keys = sorted(tuple(row[field] for field in key_fields) for row in bars)
                        if stored_keys != expected_keys:
                            raise SourceError('Persisted period readback failed.')
                        anchor = None
                        date_set = [b.get('datetime', b['date']) for b in bars]
                    self.repository.item(task_id, security, status='completed', phase='readback',
                        raw=raw_result, actions=event_result, qfq=qfq_result, endpoint=endpoint,
                        canonical=canonical_result,
                        period=period, period_coverage=period_coverage, granularity=granularity,
                        rows=len(bars), first_date=bars[0]['date'], last_date=bars[-1]['date'],
                        date_set_hash=digest(date_set), validation_status='passed',
                        calendar_coverage='unverified', anchor=anchor,
                        requested_end_date=params['end_date'],
                        algorithm=ALGORITHM if period == 'day' else None)
                    succeeded += 1
                except CollectionCancelled:
                    self.repository.item(task_id, security, status='cancelled')
                    raise
                except NoDataInWindow as exc:
                    unavailable += 1
                    unavailable_securities.append(security['security_id'])
                    evidence('security_unavailable', {'security_id': security['security_id']},
                             error={'type': type(exc).__name__, 'message': str(exc)})
                    self.repository.item(task_id, security, status='unavailable',
                        validation_status='not_run', error_type=type(exc).__name__, error=str(exc))
                except Exception as exc:
                    failed += 1
                    failed_securities.append(security['security_id'])
                    evidence('security_failure', {'security_id': security['security_id']},
                        error={'type': type(exc).__name__, 'message': str(exc), 'traceback': traceback.format_exc()})
                    self.repository.item(task_id, security, status='failed', validation_status='failed',
                        error_type=type(exc).__name__, error=str(exc))
                processed += 1
                self.repository.update(task_id, processed=processed, succeeded=succeeded, failed=failed,
                                       unavailable=unavailable, current_security=security['security_id'])
                evidence.receipt(self.repository.task(task_id))
            self._safe_check_cancelled(source)
            status = 'failed' if not succeeded else ('partial' if failed or canonical_failures
                                                     or coverage['calendar_coverage'] != 'verified' else 'completed')
            reasons = ['Selected-security integrity validation does not establish full-market/calendar coverage.']
            if unavailable:
                reasons.insert(0, f'{unavailable} securities had no traded bars in the requested window; '
                                  'see item unavailable receipts.')
            if canonical_failures:
                reasons.insert(0, f'{len(canonical_failures)} securities kept their RAW/task snapshot but the '
                                  'canonical QFQ series was not refreshed; see item canonical receipts.')
            if scope_missing:
                reasons.insert(0, f'{len(scope_missing)} collected identities were absent from the current '
                                  'TDX list and were skipped; see unavailable_scope.')
            if reconciled_securities:
                reasons.insert(0, f'{len(reconciled_securities)} securities had stored rows that differed '
                                  'from the source and their requested window was replaced after readback; '
                                  'see item reconciled receipts.')
            self.repository.finish(task_id, status, phase='finished', processed=processed, succeeded=succeeded, failed=failed,
                unavailable=unavailable, canonical_failed=len(canonical_failures),
                validation_status='passed' if succeeded and not failed else 'failed',
                reasons=reasons)
            self._queue_repair(task)
        except CollectionCancelled:
            self.repository.finish(task_id, 'cancelled', phase='cancelled', processed=processed, succeeded=succeeded, failed=failed)
        except Exception as exc:
            if evidence:
                evidence('task_failure', {}, error={'type': type(exc).__name__, 'message': str(exc), 'traceback': traceback.format_exc()})
            try:
                self.repository.fail_running(task_id)
            except Exception:
                LOGGER.exception('Could not mark running items interrupted task=%s', task_id)
            try:
                self.repository.finish(task_id, 'interrupted', phase='interrupted',
                                       error_type=type(exc).__name__, error=str(exc),
                                       processed=processed, succeeded=succeeded, failed=failed)
            except Exception:
                LOGGER.exception('Could not persist interrupted status task=%s', task_id)
            self._queue_repair({'task_id': task_id, 'repair_of': task.get('repair_of'),
                                'status': 'interrupted'})
        finally:
            try:
                if source is not None and hasattr(source, 'close'):
                    source.close()
            finally:
                if evidence:
                    final_task = self.repository.task(task_id)
                    try:
                        evidence.receipt(final_task)
                    except Exception as exc:
                        LOGGER.exception('Final receipt failed task=%s; temporary input retained', task_id)
                        evidence('receipt_failure', {}, error={
                            'type': type(exc).__name__, 'message': str(exc),
                            'traceback': traceback.format_exc()})
                        if final_task['status'] != 'failed':
                            self.repository.finish(task_id, 'failed', phase='failed',
                                error_type=type(exc).__name__, error=str(exc),
                                processed=processed, succeeded=succeeded, failed=failed)

    def repair(self, task_id):
        """Create a new task for the failed securities of a partial/failed task."""
        task = self.repository.task(task_id)
        if not task:
            return None
        if task['status'] not in ('partial', 'failed', 'interrupted'):
            raise TaskConflict('Only partial/failed/interrupted tasks can be repaired.')
        parameters = task['parameters']
        requested = parameters.get('securities')
        rows = self.repository.item_statuses(task_id)
        completed = {row['security_id'] for row in rows
                     if row.get('status') == 'completed' and row.get('security_id')}
        failed = {row['security_id'] for row in rows
                  if row.get('status') == 'failed' and row.get('security_id')}
        unavailable = {row['security_id'] for row in rows
                       if row.get('status') == 'unavailable' and row.get('security_id')}
        if requested:
            # Interrupted tasks leave securities without any item; retry every incomplete one.
            # A no-traded-bar window is a deterministic gap; re-running the same window
            # cannot produce data, so leave those securities for the next scheduled window.
            candidates = sorted(set(requested) - completed - unavailable)
        else:
            # Full-market tasks have no explicit list; recover it from the task
            # evidence and fall back to the collected reference universe.
            universe = self._evidence_universe(task_id) or self.repository.security_ids()
            candidates = sorted(set(universe) - completed - unavailable)
            if not candidates:
                candidates = sorted(failed - unavailable)
        if not candidates:
            raise TaskConflict('No failed or unprocessed securities to repair.')
        if len(candidates) > 10000:
            raise TaskConflict('Too many securities to repair (limit 10000).')
        depth = int(task.get('repair_depth') or 0)
        if depth >= 3:
            raise TaskConflict('Repair chain depth limit (3) reached; leave for the next scheduled collection.')
        payload = {
            'start_date': parameters['start_date'],
            'end_date': parameters['end_date'],
            # Repair must overwrite the failed/incomplete window from the source;
            # incremental insert_immutable cannot resolve rows left by an earlier
            # partial task when the source returns revised values.
            'mode': 'full',
            'securities': candidates,
        }
        for field in ('source_mode', 'period'):
            if parameters.get(field):
                payload[field] = parameters[field]
        return self.submit(payload, repair_of=task_id, repair_depth=depth + 1)

    def _queue_repair(self, task, failed_securities=None):
        if int(task.get('repair_depth') or 0) >= 3:
            return
        try:
            parent = self.repository.task(task['task_id'])
            if not parent or parent.get('status') not in ('partial', 'failed', 'interrupted'):
                return
            repaired = self.repair(task['task_id'])
        except TaskConflict:
            return
        except Exception:
            LOGGER.exception('Auto repair submission failed task=%s', task['task_id'])
            return
        if repaired:
            LOGGER.info('Auto repair queued task=%s parent=%s', repaired['task_id'], task['task_id'])

    def close(self):
        with self.lock:
            task_ids = list(self.futures)
        for task_id in task_ids:
            self.repository.cancel(task_id)
        self.worker.shutdown(wait=True)
        self.http_executor.shutdown(wait=True)
