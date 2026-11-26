"""Opt-in research funnel HTTP surface, independent of QA's account bootstrap."""
from __future__ import annotations

import asyncio
from functools import partial
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from uuid import uuid4

from pymongo.errors import PyMongoError
from tornado.web import RequestHandler

TERMINAL = ('completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled')
SIGNALS = ('all', 'buy', 'watch', 'skip', 'unavailable')
SORTS = ('rank', 'score', 'probability', 'potential')
SECURITY_ID = re.compile(r'^(SH|SZ|BJ):\d{6}$')


def bounded_int(payload: dict[str, Any], name: str, default: int,
                low: int, high: int) -> int:
    value = payload.get(name, default)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{name} must be an integer') from exc
    if not low <= number <= high:
        raise ValueError(f'{name} must be {low}..{high}')
    return number


class FunnelHandler(RequestHandler):
    def initialize(self, manager: Any) -> None:
        self.manager = manager

    def set_default_headers(self) -> None:
        self.set_header('Content-Type', 'application/json; charset=UTF-8')
        self.set_header('Cache-Control', 'no-store')

    async def invoke(self, function, *args, **kwargs):
        try:
            call = partial(function, *args, **kwargs)
            return await asyncio.get_running_loop().run_in_executor(self.manager.http_executor, call)
        except ValueError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
        except PyMongoError as exc:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error_type': type(exc).__name__, 'error': str(exc)})
        except RuntimeError as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})

    def not_found(self, message: str = 'Run not found.') -> None:
        self.set_status(404)
        self.finish({'status': 'unavailable', 'error': message})

    def bad_request(self, message: str) -> None:
        self.set_status(400)
        self.finish({'status': 'failed', 'error': message})

    async def repository_run(self, run_id: str) -> dict[str, Any] | None:
        return await self.invoke(self.manager.repository.run, run_id)

    async def get(self, action: str | None = None, run_id: str | None = None,
                  subaction: str | None = None) -> None:
        if action == 'defaults':
            result = await self.invoke(self.manager.inputs.defaults)
        elif action == 'preflight':
            result = await self.invoke(self.manager.preflight, self.get_argument('as_of_date', ''))
        elif action == 'runs' and run_id:
            if subaction == 'logs/stream':
                await self.stream_logs(run_id)
                return
            if subaction == 'cancel':
                self.set_status(405)
                self.finish({'status': 'failed', 'error': 'Cancellation requires POST.'})
                return
            if subaction == 'logs':
                await self.get_logs(run_id)
                return
            if subaction == 'candidates':
                await self.get_candidates(run_id)
                return
            if subaction == 'candidate':
                await self.get_candidate(run_id)
                return
            if subaction == 'backtest':
                await self.get_run_backtest(run_id)
                return
            if subaction == 'pit':
                await self.get_run_pit(run_id)
                return
            run = await self.repository_run(run_id)
            if not self._finished and run is None:
                self.not_found()
                return
            counter = getattr(self.manager.repository, 'run_counts', None)
            if run is not None and counter is not None and not run.get('signal_counts'):
                counts = await self.invoke(counter, run_id)
                run.update(counts or {})
            if subaction == 'summary':
                result = await self.invoke(self.manager.repository.summary, run_id)
            else:
                result = run
        else:
            rows = await self.invoke(self.manager.repository.runs)
            result = {'items': rows}
        if not self._finished:
            self.write(result)

    async def get_candidates(self, run_id: str) -> None:
        try:
            offset, limit = int(self.get_argument('offset', '0')), int(self.get_argument('limit', '100'))
            if not 0 <= offset <= 100000 or not 1 <= limit <= 200:
                raise ValueError('invalid pagination')
        except ValueError:
            self.bad_request('offset=0..100000 and limit=1..200 required.')
            return
        signal = self.get_argument('signal', 'all')
        sort = self.get_argument('sort', 'rank')
        query = self.get_argument('q', '').strip()
        sector = self.get_argument('sector', '').strip()
        if signal not in SIGNALS:
            self.bad_request('signal must be one of: ' + ', '.join(SIGNALS))
            return
        if sort not in SORTS:
            self.bad_request('sort must be one of: ' + ', '.join(SORTS))
            return
        if len(query) > 64 or len(sector) > 64:
            self.bad_request('q and sector are limited to 64 characters.')
            return
        run = await self.repository_run(run_id)
        if not self._finished and run is None:
            self.not_found()
            return
        page = getattr(self.manager.repository, 'candidate_page', None)
        if page is not None:
            result = await self.invoke(page, run_id, offset, limit, signal, query, sector, sort)
        else:
            rows = await self.invoke(self.manager.repository.candidates, run_id, offset, limit)
            result = {'total': len(rows), 'items': rows, 'summary': {}}
        if not self._finished:
            self.write(dict(result, run_id=run_id, offset=offset, limit=limit,
                            signal=signal, sort=sort, q=query, sector=sector))

    async def get_candidate(self, run_id: str) -> None:
        security_id = self.get_argument('security_id', '').strip()
        if not SECURITY_ID.match(security_id):
            self.bad_request('security_id must use SH|SZ|BJ:NNNNNN.')
            return
        run = await self.repository_run(run_id)
        if not self._finished and run is None:
            self.not_found()
            return
        finder = getattr(self.manager.repository, 'candidate', None)
        if finder is None:
            self.not_found('Candidate lookup is unavailable.')
            return
        row = await self.invoke(finder, run_id, security_id)
        if not self._finished and row is None:
            self.not_found('Candidate not found.')
            return
        if not self._finished:
            self.write({'run_id': run_id, 'item': row})

    async def get_run_backtest(self, run_id: str) -> None:
        repository = getattr(self.manager, 'backtest_repository', None)
        if repository is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'backtest repository is not attached'})
            return
        signal = self.get_argument('signal', 'all')
        if signal not in SIGNALS:
            self.bad_request('signal must be all|buy|watch|skip|unavailable.')
            return
        try:
            horizon = int(self.get_argument('horizon', '0')) or None
        except ValueError:
            self.bad_request('horizon must be an integer.')
            return
        trades = await self.invoke(repository.trades, run_id=run_id, signal=signal,
                                   horizon=horizon)
        summarize = getattr(self.manager, 'backtest_summarize', None)
        if summarize is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'backtest summarizer is not attached'})
            return
        if not self._finished:
            self.write(dict(summarize(trades), run_id=run_id, signal=signal, horizon=horizon))

    async def get_run_pit(self, run_id: str) -> None:
        auditor = getattr(self.manager, 'pit_auditor', None)
        if auditor is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'PIT auditor is not attached'})
            return
        try:
            audit = await self.invoke(auditor.audit_run, run_id)
        except ValueError as exc:
            self.not_found(str(exc))
            return
        if not self._finished:
            self.write(audit)

    async def get_logs(self, run_id: str) -> None:
        try:
            after = int(self.get_argument('after', '0'))
            limit = int(self.get_argument('limit', '500'))
            if not 0 <= after <= 10_000_000 or not 1 <= limit <= 1000:
                raise ValueError('invalid log cursor')
        except ValueError:
            self.bad_request('after=0..10000000 and limit=1..1000 required.')
            return
        run = await self.repository_run(run_id)
        if not self._finished and run is None:
            self.not_found()
            return
        reader = getattr(self.manager.repository, 'logs', None)
        latest_reader = getattr(self.manager.repository, 'log_latest', None)
        if reader is None:
            self.write({'run_id': run_id, 'items': [], 'next': 0, 'latest': None, 'available': False})
            return
        items = await self.invoke(reader, run_id, after, limit) or []
        latest = await self.invoke(latest_reader, run_id) if latest_reader is not None else None
        if not self._finished:
            self.write({'run_id': run_id, 'items': items,
                        'next': items[-1].get('sequence', after) if items else after,
                        'latest': latest, 'available': latest is not None})

    async def stream_logs(self, run_id: str) -> None:
        try:
            after = int(self.get_argument('after', '0'))
            if not 0 <= after <= 10_000_000:
                raise ValueError
        except ValueError:
            self.bad_request('after=0..10000000 required.')
            return
        reader = getattr(self.manager.repository, 'logs', None)
        if reader is None:
            self.bad_request('Log streaming is unavailable.')
            return
        self.set_header('Content-Type', 'text/event-stream; charset=UTF-8')
        self.set_header('Cache-Control', 'no-store')
        self.set_header('X-Accel-Buffering', 'no')
        self.write(': funnel-log-stream\n\n')
        await self.flush()
        while not self._finished:
            items = await self.invoke(reader, run_id, after, 200) or []
            for item in items:
                after = max(after, int(item.get('sequence', after)))
                self.write('data: ' + json.dumps(item, ensure_ascii=False, default=str) + '\n\n')
            if items:
                await self.flush()
            run = await self.repository_run(run_id)
            if run is None:
                self.write('event: done\ndata: {"status":"unavailable"}\n\n')
                await self.flush()
                return
            if run.get('status') in TERMINAL and not items:
                payload = {'status': run.get('status'), 'run_id': run_id, 'next': after}
                self.write('event: done\ndata: ' + json.dumps(payload, ensure_ascii=False) + '\n\n')
                await self.flush()
                return
            await asyncio.sleep(1)

    async def post(self, action: str | None = None, run_id: str | None = None,
                   subaction: str | None = None) -> None:
        if action != 'runs' or run_id and subaction != 'cancel':
            self.set_status(405)
            self.finish({'status': 'failed', 'error': 'POST /runs or POST /runs/{id}/cancel required.'})
            return
        if run_id:
            result = await self.invoke(self.manager.cancel, run_id)
            if not self._finished and result is None:
                self.not_found()
                return
        else:
            try:
                payload = json.loads(self.request.body.decode('utf-8'))
            except (ValueError, UnicodeError):
                self.set_status(400)
                self.finish({'status': 'failed', 'error': 'Valid UTF-8 JSON required.'})
                return
            result = await self.invoke(self.manager.submit, payload)
            if not self._finished:
                self.set_status(202)
        if not self._finished:
            self.write(result)

    def write_error(self, status_code: int, **kwargs) -> None:
        self.finish({'status': 'failed', 'http_status': status_code, 'error': self._reason})


class FunnelBacktestHandler(FunnelHandler):
    """Read forward-outcome summaries; POST refresh evaluates one run."""

    async def get(self, action: str | None = None) -> None:
        repository = getattr(self.manager, 'backtest_repository', None)
        if repository is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'backtest repository is not attached'})
            return
        if action != 'summary':
            self.set_status(404)
            self.finish({'status': 'unavailable', 'error': 'Unknown backtest action.'})
            return
        signal = self.get_argument('signal', 'all')
        if signal not in SIGNALS:
            self.bad_request('signal must be all|buy|watch|skip|unavailable.')
            return
        try:
            horizon = int(self.get_argument('horizon', '0')) or None
        except ValueError:
            self.bad_request('horizon must be an integer.')
            return
        run_id = self.get_argument('run_id', '') or None
        trades = await self.invoke(repository.trades, run_id=run_id, signal=signal,
                                   horizon=horizon, start=self.get_argument('start', '') or None,
                                   end=self.get_argument('end', '') or None)
        summarize = getattr(self.manager, 'backtest_summarize', None)
        if summarize is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'backtest summarizer is not attached'})
            return
        if not self._finished:
            self.write(dict(summarize(trades), run_id=run_id, signal=signal, horizon=horizon))

    async def post(self, action: str | None = None) -> None:
        if action != 'refresh':
            self.set_status(405)
            self.finish({'status': 'failed', 'error': 'POST /api/backtest/refresh required.'})
            return
        run_id = self.get_argument('run_id', '').strip()
        if not run_id:
            self.bad_request('run_id is required.')
            return
        try:
            result = await self.invoke(self.refresh, run_id)
        except ValueError as exc:
            self.bad_request(str(exc))
            return
        if not self._finished:
            if result.get('status') == 'unavailable':
                self.set_status(409)
            self.write(result)

    def refresh(self, run_id: str) -> dict[str, Any]:
        repository = getattr(self.manager, 'backtest_repository', None)
        source = getattr(self.manager, 'backtest_source', None)
        if repository is None or source is None:
            raise ValueError('backtest sources are not attached')
        database = self.manager.repository.db
        run = database.funnel_scan_runs.find_one(
            {'run_id': run_id, 'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)
        if run is None:
            raise ValueError('run not found')
        candidates = list(database.funnel_scan_candidates.find(
            {'run_id': run_id, 'environment': 'dev', 'signal': {'$in': ['buy', 'watch']}},
            {'_id': 0, 'security_id': 1, 'name': 1, 'signal': 1, 'sector': 1, 'details': 1},
            max_time_ms=30000))
        auditor = getattr(self.manager, 'pit_auditor', None)
        pit_repository = getattr(self.manager, 'pit_repository', None)
        if auditor is None or pit_repository is None:
            raise ValueError('PIT auditor is not attached')
        audit = auditor.audit_run(run_id)
        pit_repository.upsert(audit)
        if not audit.get('ready'):
            return {'status': 'unavailable', 'run_id': run_id, 'audit': audit,
                    'error': '; '.join(audit.get('blocking_reasons') or ['PIT audit failed'])}
        factory = getattr(self.manager, 'backtest_runner_factory', None)
        if factory is None:
            raise ValueError('backtest runner is not attached')
        runner = factory(source, pit_audit=auditor.audit_run, require_pit=True)
        rows = runner.evaluate_run(run, candidates)
        repository.upsert_trades(rows)
        summary = getattr(self.manager, 'backtest_summarize')(rows)
        repository.record_refresh({'run_id': run_id, 'summary': summary})
        return dict(summary, run_id=run_id, audit=audit)


class FunnelPositionHandler(FunnelHandler):
    """Dedicated funnel_paper position tasks; research bookkeeping only."""

    async def get(self, action: str | None = None, task_id: str | None = None) -> None:
        service = getattr(self.manager, 'paper_positions', None)
        accounts = getattr(self.manager, 'accounts', None)
        if service is None or accounts is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'paper position service is not attached'})
            return
        if action == 'accounts':
            result = await self.invoke(accounts.list, 'backtest')
        else:
            result = {'items': await self.invoke(
                service.list_tasks, run_id=self.get_argument('run_id', '') or None)}
        if not self._finished:
            self.write(result)

    async def post(self, action: str | None = None, task_id: str | None = None) -> None:
        if action == 'refresh-bars':
            from QUANTAXIS.QASU.daily_schedule import submit_held_intraday_bars
            result = await self.invoke(submit_held_intraday_bars, True)
            if not self._finished:
                self.write(result)
            return
        if action and action != 'monitor' and task_id is None:
            task_id, action = action, None
        service = getattr(self.manager, 'paper_positions', None)
        if service is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'paper position service is not attached'})
            return
        if action == 'monitor':
            result = await self.invoke(service.monitor)
            if not self._finished:
                self.write(result)
            return
        if task_id:
            try:
                result = await self.invoke(service.cancel, task_id)
            except ValueError as exc:
                self.bad_request(str(exc))
                return
            except RuntimeError as exc:
                self.set_status(409)
                self.finish({'status': 'conflict', 'error': str(exc)})
                return
            if not self._finished:
                self.write(result)
            return
        try:
            payload = json.loads(self.request.body.decode('utf-8'))
        except (ValueError, UnicodeError):
            self.bad_request('Valid UTF-8 JSON body required.')
            return
        if not isinstance(payload, dict):
            self.bad_request('JSON object required.')
            return
        run_id = str(payload.get('run_id') or '').strip()
        security_id = str(payload.get('security_id') or '').strip()
        if not run_id or not SECURITY_ID.match(security_id):
            self.bad_request('run_id and SH|SZ|BJ:NNNNNN security_id required.')
            return
        try:
            task = await self.invoke(
                service.create_task, run_id, security_id,
                account_cookie=str(payload.get('account_cookie') or 'funnel_paper'),
                quantity=payload.get('quantity'))
        except ValueError as exc:
            self.bad_request(str(exc))
            return
        except RuntimeError as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})
            return
        if not self._finished:
            self.write(task)


class FunnelPitHandler(FunnelHandler):
    """Read-only strict-PIT audit for one as-of date."""

    async def get(self, action: str | None = None) -> None:
        auditor = getattr(self.manager, 'pit_auditor', None)
        if auditor is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'PIT auditor is not attached'})
            return
        if action != 'audit':
            self.set_status(404)
            self.finish({'status': 'unavailable', 'error': 'Unknown PIT action.'})
            return
        as_of = self.get_argument('as_of_date', '').strip()
        if not as_of:
            self.bad_request('as_of_date is required.')
            return
        try:
            report = await self.invoke(auditor.audit, as_of)
        except ValueError as exc:
            self.bad_request(str(exc))
            return
        if not self._finished:
            self.write(report)


class FunnelModelHandler(FunnelHandler):
    """Model registry, reload, activation and training task surface."""

    async def get(self, version: str | None = None, action: str | None = None) -> None:
        registry = getattr(self.manager, 'registry', None)
        if registry is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'model registry is not attached'})
            return
        if version is None:
            rows = await self.invoke(registry.list, 100)
            active = await self.invoke(registry.active)
            source = getattr(self.manager.inputs, 'model_source', None)
            describe = source.describe() if source is not None else None
            if not self._finished:
                self.write({'items': rows, 'active': active, 'runtime': describe,
                            'active_manifest': str(getattr(self.manager, 'active_manifest', ''))})
            return
        if version == 'train' and action == 'window':
            await self.training_window()
            return
        row = await self.invoke(registry.get, version)
        if not self._finished and row is None:
            self.not_found('Model version not found.')
            return
        if not self._finished:
            self.write(row)

    async def training_window(self) -> None:
        as_of = self.get_argument('as_of', '')
        try:
            from datetime import date
            if date.fromisoformat(as_of).isoformat() != as_of:
                raise ValueError
        except ValueError:
            self.bad_request('as_of requires YYYY-MM-DD')
            return
        try:
            horizon = int(self.get_argument('horizon', '10'))
            if not 1 <= horizon <= 60:
                raise ValueError
        except ValueError:
            self.bad_request('horizon must be 1..60')
            return
        method = getattr(self.manager.inputs, 'training_window', None)
        if method is None:
            self.set_status(503)
            self.finish({'status': 'unavailable',
                         'error': 'training window availability is not attached'})
            return
        result = await self.invoke(method, as_of, horizon=horizon)
        if not self._finished:
            self.write(result)

    async def post(self, version: str | None = None, action: str | None = None) -> None:
        registry = getattr(self.manager, 'registry', None)
        if registry is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'model registry is not attached'})
            return
        if version == 'reload' or action == 'reload':
            try:
                result = await self.invoke(self.manager.reload_model)
            except (RuntimeError, ValueError) as exc:
                self.set_status(409)
                self.finish({'status': 'conflict', 'error': str(exc)})
                return
            if not self._finished:
                self.write({'status': 'reloaded', 'runtime': result})
            return
        if version == 'train' or action == 'train':
            await self.start_training()
            return
        if version and action == 'activate':
            try:
                row = await self.invoke(registry.activate, version, operator='web_ui',
                                        reason='manual activation from funnel UI')
                runtime = await self.invoke(self.manager.reload_model)
            except (RuntimeError, ValueError) as exc:
                self.set_status(404 if 'not found' in str(exc) else 409)
                self.finish({'status': 'failed', 'error': str(exc)})
                return
            if not self._finished:
                self.write({'status': 'activated', 'model': row, 'runtime': runtime})
            return
        self.set_status(405)
        self.finish({'status': 'failed', 'error': 'POST /api/models/{version}/activate, /train or /reload'})

    async def start_training(self) -> None:
        try:
            payload = json.loads(self.request.body.decode('utf-8')) if self.request.body else {}
        except (ValueError, UnicodeError):
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'Valid UTF-8 JSON required.'})
            return
        as_of = str(payload.get('as_of') or self.get_argument('as_of', ''))
        try:
            from datetime import date
            if date.fromisoformat(as_of).isoformat() != as_of:
                raise ValueError
        except ValueError:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'as_of requires YYYY-MM-DD'})
            return
        root = Path(__file__).resolve().parents[3]
        try:
            train_days = bounded_int(payload, 'train_days', 180, 60, 500)
            valid_days = bounded_int(payload, 'valid_days', 30, 10, 120)
            test_days = bounded_int(payload, 'test_days', 30, 10, 120)
            gap_days = bounded_int(payload, 'gap_days', 10, 0, 60)
            horizon = bounded_int(payload, 'horizon', 10, 1, 60)
            limit = bounded_int(payload, 'limit', 0, 0, 6000)
            n_estimators = bounded_int(payload, 'n_estimators', 300, 10, 2000)
            n_jobs = bounded_int(payload, 'n_jobs', 4, 1, 32)
            if gap_days < horizon:
                raise ValueError('gap_days must be >= horizon to purge label overlap')
        except ValueError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
            return
        window_method = getattr(self.manager.inputs, 'training_window', None)
        if window_method is None:
            self.set_status(503)
            self.finish({'status': 'unavailable',
                         'error': 'training window availability is not attached'})
            return
        window = await self.invoke(window_method, as_of, horizon=horizon)
        if self._finished:
            return
        required = train_days + valid_days + test_days + 2 * gap_days + horizon
        available = int(window.get('available_dates') or 0)
        if required > available:
            self.bad_request(
                f'training window needs {required} trading days but only {available} '
                f'are available (max train_days={window.get("max_train_days")})')
            return
        run_id = 'xgb_train_' + uuid4().hex[:20]
        config = {
            'as_of': as_of, 'limit': limit, 'n_estimators': n_estimators,
            'n_jobs': n_jobs, 'activate': bool(payload.get('activate', True)),
            'train_days': train_days, 'valid_days': valid_days,
            'test_days': test_days, 'gap_days': gap_days, 'horizon': horizon,
        }
        registry = self.manager.registry
        try:
            await self.invoke(registry.start_training, run_id, config)
        except RuntimeError as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})
            return
        log_dir = Path('/tmp/opencode')
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f'{run_id}.log'
        command = [sys.executable, '-B', str(root / 'run/train_funnel_model.py'),
                   '--as-of', as_of, '--training-run-id', run_id,
                   '--n-estimators', str(config['n_estimators']),
                   '--n-jobs', str(config['n_jobs']),
                   '--train-days', str(config['train_days']),
                   '--valid-days', str(config['valid_days']),
                   '--test-days', str(config['test_days']),
                   '--gap-days', str(config['gap_days']),
                   '--horizon', str(config['horizon'])]
        if config['limit']:
            command.extend(['--limit', str(config['limit'])])
        if config['activate']:
            command.append('--activate')
        try:
            with log_path.open('a', encoding='utf-8') as stream:
                process = subprocess.Popen(command, cwd=str(root), stdout=stream,
                                           stderr=subprocess.STDOUT, start_new_session=True)
        except Exception as exc:
            await self.invoke(registry.finish_training, run_id, status='failed',
                              phase='spawn_failed', error=f'{type(exc).__name__}: {exc}')
            self.set_status(500)
            self.finish({'status': 'failed', 'error': str(exc)})
            return
        await self.invoke(registry.update_training, run_id, status='running',
                          phase='starting', pid=process.pid, log_path=str(log_path))
        if not self._finished:
            self.set_status(202)
            self.write({'status': 'queued', 'training_run_id': run_id,
                        'pid': process.pid, 'log_path': str(log_path), 'config': config})


class FunnelTrainingHandler(FunnelHandler):
    def get(self, training_run_id: str | None = None) -> None:
        registry = getattr(self.manager, 'registry', None)
        if registry is None:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': 'model registry is not attached'})
            return
        if training_run_id:
            row = registry.training_run(training_run_id)
            if row is None:
                self.not_found('Training run not found.')
                return
            self.write(row)
        else:
            self.write({'items': registry.training_runs(50),
                        'active': registry.active_training()})


class FunnelStockHandler(FunnelHandler):
    """Read-only stock summary, bars, timeline and per-run snapshot."""

    def market(self):
        module = getattr(self.manager, 'market_view', None)
        if module is None:
            raise RuntimeError('stock market view is not attached')
        return module

    async def get(self, security_id: str, action: str, run_id: str | None = None) -> None:
        market = self.market()
        if action == 'summary':
            result = await self.invoke(market.stock_summary, self.manager.repository.db,
                                        security_id, run_id=self.get_argument('run_id', '') or None)
        elif action == 'bars':
            try:
                limit = int(self.get_argument('limit', '300'))
                if not 1 <= limit <= 600:
                    raise ValueError
            except ValueError:
                self.bad_request('limit=1..600 required.')
                return
            adjustment = self.get_argument('adjustment', 'qfq')
            if adjustment not in ('qfq', 'raw'):
                self.bad_request('adjustment must be qfq or raw.')
                return
            result = await self.invoke(market.stock_bars, self.manager.repository.db,
                                        security_id, run_id=self.get_argument('run_id', '') or None,
                                        adjustment=adjustment, limit=limit)
        elif action == 'signals' and run_id:
            result = await self.invoke(market.stock_snapshot, self.manager.repository.db,
                                        security_id, run_id)
        elif action == 'signals':
            try:
                limit = int(self.get_argument('limit', '100'))
                if not 1 <= limit <= 100:
                    raise ValueError
            except ValueError:
                self.bad_request('limit=1..100 required.')
                return
            items = await self.invoke(market.stock_timeline, self.manager.repository.db,
                                      security_id, limit=limit)
            result = {'security_id': security_id, 'items': items, 'count': len(items)}
        else:
            self.set_status(404)
            self.finish({'status': 'unavailable', 'error': 'Unknown stock action.'})
            return
        if not self._finished:
            self.write(result)


def funnel_routes(manager: Any) -> list[tuple]:
    return [
        (r'/strategies/funnel/api/stocks/((?:SH|SZ|BJ):[0-9]{6})/(summary|bars|signals)'
         r'(?:/([0-9a-f]{32}))?/?', FunnelStockHandler, {'manager': manager}),
        (r'/strategies/funnel/api/models/?', FunnelModelHandler, {'manager': manager}),
        (r'/strategies/funnel/api/models/([A-Za-z0-9_.-]+)(?:/(activate|reload|train|window))?/?',
         FunnelModelHandler, {'manager': manager}),
        (r'/strategies/funnel/api/training/?', FunnelTrainingHandler, {'manager': manager}),
        (r'/strategies/funnel/api/training/([A-Za-z0-9_.-]+)/?', FunnelTrainingHandler,
         {'manager': manager}),
        (r'/strategies/funnel/api/backtest/(summary|refresh)/?',
         FunnelBacktestHandler, {'manager': manager}),
        (r'/strategies/funnel/api/pit/(audit)/?',
         FunnelPitHandler, {'manager': manager}),
        (r'/strategies/funnel/api/positions/(accounts|monitor|refresh-bars)/?',
         FunnelPositionHandler, {'manager': manager}),
        (r'/strategies/funnel/api/positions/?',
         FunnelPositionHandler, {'manager': manager}),
        (r'/strategies/funnel/api/positions/([^/]+)/cancel/?',
         FunnelPositionHandler, {'manager': manager}),
        (r'/strategies/funnel/api(?:/(defaults|preflight|runs))?'
         r'(?:/([0-9a-f]{32})(?:/(logs/stream|logs|candidates|candidate|summary|cancel|backtest|pit))?)?',
         FunnelHandler, {'manager': manager}),
    ]
