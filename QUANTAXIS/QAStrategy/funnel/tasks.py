"""Explicitly initialized dev research run persistence and bounded task lifecycle."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import logging
from threading import Lock
from typing import Any
from uuid import uuid4
import traceback
from zoneinfo import ZoneInfo


from .funnel import FunnelScanner
from .parameters import FunnelParameters

logger = logging.getLogger(__name__)
TERMINAL = ('completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled')


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScanConflict(RuntimeError):
    pass


def validate_request(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict) or set(payload) != {'as_of_date', 'target_date', 'budget_yuan'}:
        raise ValueError('Provide exactly as_of_date, target_date and budget_yuan.')
    for key in ('as_of_date', 'target_date'):
        if not isinstance(payload[key], str) or date.fromisoformat(payload[key]).isoformat() != payload[key]:
            raise ValueError(f'{key}: YYYY-MM-DD required')
    if payload['target_date'] <= payload['as_of_date']:
        raise ValueError('target_date must be later than as_of_date; it is not an execution guarantee')
    if date.fromisoformat(payload['as_of_date']) > datetime.now(ZoneInfo('Asia/Shanghai')).date():
        raise ValueError('as_of_date cannot be in the future')
    if not isinstance(payload['budget_yuan'], str):
        raise ValueError('budget_yuan must be an exact decimal string')
    try:
        budget = Decimal(payload['budget_yuan'])
    except InvalidOperation as exc:
        raise ValueError('invalid budget_yuan') from exc
    if not budget.is_finite() or not 0 < budget <= Decimal('1000000000'):
        raise ValueError('budget_yuan out of bounds')
    return dict(payload, budget_yuan=str(budget))




class FunnelTaskManager:
    def __init__(self, repository: Any, inputs: Any, parameters: FunnelParameters | None = None,
                 *, scanner: FunnelScanner | None = None):
        self.repository, self.inputs = repository, inputs
        self.parameters = parameters if parameters is not None else FunnelParameters.load()
        self.scanner = scanner if scanner is not None else FunnelScanner(self.parameters)
        self.http_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='funnel-http')
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='funnel-scan')
        self._lock = Lock()
        self._futures: dict[str, Any] = {}
        self._closed = False

    def preflight(self, as_of_date: str) -> dict[str, Any]:
        report = self.inputs.preflight(as_of_date)
        return dict(report, parameter_version=self.parameters.version, parameter_hash=self.parameters.hash,
                    source_commit=self.parameters.source_commit, mode='research')

    def submit(self, payload: Any) -> dict[str, Any]:
        request = validate_request(payload)
        with self._lock:
            if self._closed:
                raise ScanConflict('Funnel manager is shutting down.')
            run_id = uuid4().hex
            task = dict(_id=run_id, run_id=run_id, strategy_id='funnel', environment='dev', mode='research',
                        status='pending', phase='preflight', parameters=request, created_at=now(),
                        updated_at=now(), processed=0, total=0, cancel_requested=False,
                        parameter_version=self.parameters.version, parameter_hash=self.parameters.hash,
                        source_commit=self.parameters.source_commit, production_eligible=False)
            self.repository.create(task)
            future = self.worker.submit(self._execute, run_id, request)
            self._futures[run_id] = future
            future.add_done_callback(lambda _: self._discard(run_id))
        return {key: value for key, value in task.items() if key != '_id'}

    def _discard(self, run_id: str) -> None:
        # RLock is deliberately avoided: callbacks may run immediately; the
        # future map is only diagnostic and dict.pop is atomic under the GIL.
        self._futures.pop(run_id, None)

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        return self.repository.cancel(run_id)

    def _cancelled(self, run_id: str) -> bool:
        task = self.repository.run(run_id)
        return task is None or bool(task.get('cancel_requested')) or self._closed

    def _execute(self, run_id: str, request: dict[str, str]) -> None:
        try:
            self.repository.update(run_id, status='running', phase='preflight')
            report = self.preflight(request['as_of_date'])
            self.repository.update(run_id, preflight=report)
            if self._cancelled(run_id):
                self.repository.update(run_id, terminal=True, status='cancelled', phase='finished', finished_at=now())
                return
            if not report['ready']:
                self.repository.update(run_id, terminal=True, status=report['status'], phase='blocked',
                                       blocking_reasons=report['blocking_reasons'], finished_at=now(),
                                       result={'status': report['status'], 'candidate_count': 0,
                                               'business_success': False, 'production_eligible': False})
                return
            # Implementations must supply the complete typed contract; no fallback
            # into source PostgreSQL, a cache, proxies or live collection is allowed.
            context, market, stocks = self.inputs.load(request, run_id, self.parameters)
            self.repository.update(run_id, phase='scoring', total=len(stocks))

            def progress(done, total, candidate):
                if done % 25 == 0 or done == total:
                    self.repository.update(run_id, processed=done, total=total,
                                           current_security=candidate.security_id)

            result = self.scanner.run(
                context, market, stocks, cancelled=lambda: self._cancelled(run_id), progress=progress)
            if self._cancelled(run_id) and result.status != 'cancelled':
                result.status = 'cancelled'
                result.errors.append('cancelled before result admission')
                for candidate in result.candidates:
                    candidate.signal, candidate.capacity_pass = 'skip', False
            self.repository.save_result(run_id, result.to_dict())
        except Exception as exc:
            logger.exception('funnel run %s failed', run_id)
            self.repository.update(run_id, terminal=True, status='failed', phase='failed',
                                   error_type=type(exc).__name__, error=str(exc),
                                   error_traceback=traceback.format_exc(), finished_at=now())

    def close(self) -> None:
        self._closed = True
        self.worker.shutdown(wait=True, cancel_futures=False)
        self.http_executor.shutdown(wait=True, cancel_futures=False)
