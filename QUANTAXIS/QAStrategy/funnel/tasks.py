"""Explicitly initialized dev research run persistence and bounded task lifecycle."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import logging
from threading import Event, Lock, Thread, current_thread
import time
from typing import Any, Callable
from uuid import uuid4
import traceback
from zoneinfo import ZoneInfo


from .contracts import InputCancelled
from .funnel import FunnelScanner
from .parameters import FunnelParameters

logger = logging.getLogger(__name__)
TERMINAL = ('completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled')
HEARTBEAT_SECONDS = 15
STALE_SECONDS = 180
RECOVERY_SECONDS = 30
MAX_RUN_SECONDS = 7200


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
                 *, scanner: FunnelScanner | None = None,
                 heartbeat_seconds: int = HEARTBEAT_SECONDS,
                 stale_seconds: int = STALE_SECONDS,
                 recovery_seconds: int = RECOVERY_SECONDS,
                 max_run_seconds: int = MAX_RUN_SECONDS):
        self.repository, self.inputs = repository, inputs
        self.parameters = parameters if parameters is not None else FunnelParameters.load()
        self.scanner = scanner if scanner is not None else FunnelScanner(self.parameters)
        self.instance_id = uuid4().hex
        self.heartbeat_seconds = max(1, int(heartbeat_seconds))
        self.stale_seconds = max(self.heartbeat_seconds * 2, int(stale_seconds))
        self.recovery_seconds = max(1, int(recovery_seconds))
        self.max_run_seconds = max(1, int(max_run_seconds))
        self.http_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='funnel-http')
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='funnel-scan')
        self._lock = Lock()
        self._futures: dict[str, Any] = {}
        self._closed = False
        self._active_run: str | None = None
        self._active_started: float | None = None
        self._watchdog_stop = Event()
        self._watchdog: Thread | None = None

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
                        instance_id=self.instance_id, heartbeat_at=now(),
                        parameter_version=self.parameters.version, parameter_hash=self.parameters.hash,
                        source_commit=self.parameters.source_commit, production_eligible=False)
            self.repository.create(task)
            self._log(run_id, '扫描已排队；参数 as_of=%s target=%s budget=%s' % (
                request['as_of_date'], request['target_date'], request['budget_yuan']),
                phase='pending')
            future = self.worker.submit(self._execute, run_id, request)
            self._futures[run_id] = future
            future.add_done_callback(lambda _: self._discard(run_id))
        return {key: value for key, value in task.items() if key != '_id'}

    def _discard(self, run_id: str) -> None:
        # RLock is deliberately avoided: callbacks may run immediately; the
        # future map is only diagnostic and dict.pop is atomic under the GIL.
        self._futures.pop(run_id, None)

    def start(self) -> None:
        """Start the liveness watchdog; the launcher owns this lifecycle."""
        if self._watchdog is not None:
            return
        self._watchdog = Thread(target=self._watchdog_loop, name='funnel-watchdog', daemon=True)
        self._watchdog.start()

    def recover_orphans(self) -> int:
        """Fail runs left behind by a previous backend process and free the slot."""
        try:
            recovered = int(self.repository.expire_stale(
                self.recovery_seconds,
                reason='后端进程重启或心跳中断，扫描已异常关闭',
                exclude_instance=self.instance_id))
        except Exception:
            logger.exception('funnel orphan recovery failed')
            return 0
        if recovered:
            logger.warning('funnel recovered %s orphaned run(s) as failed', recovered)
        return recovered

    def _watchdog_loop(self) -> None:
        while not self._watchdog_stop.wait(self.heartbeat_seconds):
            try:
                self._watchdog_tick()
            except Exception:
                logger.exception('funnel watchdog tick failed')

    def _watchdog_tick(self) -> None:
        freshly_heartbeated = self._heartbeat_active()
        self._enforce_max_duration()
        # 刚刚心跳成功的活动运行不能被同一次 tick 判死：加载阶段单次进度回调可能
        # 间隔数十秒，先心跳再过期会形成自我误杀。仍在运行的 worker 每 tick 都会被
        # 心跳，因此不会因为被排除而漏回收；worker 线程已死时 future.done() 为真，
        # 心跳停止，stale 过期照常生效。
        self.repository.expire_stale(
            self.stale_seconds, reason='扫描心跳超时，运行已异常关闭',
            exclude_run=freshly_heartbeated)

    def _heartbeat_active(self) -> str | None:
        with self._lock:
            run_id, future = self._active_run, self._futures.get(self._active_run or '')
        if not run_id or future is None or future.done():
            return None
        self.repository.heartbeat(run_id, self.instance_id)
        return run_id

    def _enforce_max_duration(self) -> None:
        with self._lock:
            run_id, started = self._active_run, self._active_started
            future = self._futures.get(run_id or '')
        if not run_id or started is None or future is None or future.done():
            return
        if time.monotonic() - started < self.max_run_seconds:
            return
        task = self.repository.run(run_id)
        if task is None or task.get('status') in TERMINAL or task.get('cancel_requested'):
            return
        logger.warning('funnel run %s exceeded %s seconds; requesting cancellation',
                       run_id, self.max_run_seconds)
        self._log(run_id, '运行超过最大时长 %s 秒，已请求取消' % self.max_run_seconds,
                  level='warning', phase='watchdog')
        self.repository.cancel(run_id)

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            future = self._futures.get(run_id)
        if future is not None and not future.done():
            # The local worker observes the flag at its next checkpoint.
            return self.repository.cancel(run_id)
        task = self.repository.run(run_id)
        if task is None:
            return None
        if task.get('status') in TERMINAL:
            return task
        if self._heartbeat_fresh(task):
            # Another live backend owns it; only it may stop the worker.
            return self.repository.cancel(run_id)
        reason = '取消请求已生效：该运行不在当前后端进程中执行'
        self.repository.finalize(run_id, status='cancelled', error_type='Cancelled', reason=reason)
        self._log(run_id, reason, level='warning', phase='cancelled')
        return self.repository.run(run_id)

    def reload_model(self) -> dict[str, Any]:
        """Swap the live input source to the currently activated registry manifest."""
        registry = getattr(self, 'registry', None)
        factory = getattr(self, 'model_source_factory', None)
        if registry is None or factory is None:
            raise RuntimeError('model registry is not attached to this service')
        path = registry.active_manifest_path()
        source = factory(path)
        current = getattr(self.inputs, 'model_source', None)
        if current is not None and hasattr(current, 'reload'):
            current.reload()
        if hasattr(self.inputs, 'model_source'):
            self.inputs.model_source = source
        self.active_manifest = path
        return dict(source.describe(), manifest_path=str(path))

    def _heartbeat_fresh(self, task: dict[str, Any]) -> bool:
        value = task.get('heartbeat_at')
        if not value:
            return False
        try:
            observed = datetime.fromisoformat(str(value))
        except ValueError:
            return False
        if observed.tzinfo is None:
            return False
        age = (datetime.now(timezone.utc) - observed).total_seconds()
        return age <= self.stale_seconds

    def _cancelled(self, run_id: str) -> bool:
        task = self.repository.run(run_id)
        return task is None or bool(task.get('cancel_requested')) or self._closed

    def _log(self, run_id: str, message: str, level: str = 'info', **fields: Any) -> None:
        # Logging must never break the scan; older repositories may not persist logs.
        append = getattr(self.repository, 'append_log', None)
        if append is not None:
            try:
                append(run_id, level, message, **fields)
            except Exception:
                logger.exception('funnel run %s could not persist a log line', run_id)
        getattr(logger, level, logger.info)('funnel %s: %s', run_id, message)

    def _cancel_probe(self, run_id: str) -> Callable[[], bool]:
        """Throttle cancellation reads so in-load checkpoints stay cheap."""
        state = {'checked': 0.0, 'value': False}

        def probe() -> bool:
            if self._closed:
                return True
            current = time.monotonic()
            if current - state['checked'] >= 2.0:
                state['checked'] = current
                state['value'] = self._cancelled(run_id)
            return bool(state['value'])

        return probe

    def _execute(self, run_id: str, request: dict[str, str]) -> None:
        with self._lock:
            self._active_run = run_id
            self._active_started = time.monotonic()
        try:
            self.repository.update(run_id, status='running', phase='preflight',
                                   instance_id=self.instance_id, heartbeat_at=now())
            self._log(run_id, '开始数据预检：as_of=%s' % request['as_of_date'], phase='preflight')
            report = self.preflight(request['as_of_date'])
            self.repository.update(run_id, preflight=report)
            self._log(run_id, '预检完成：status=%s ready=%s components=%s' % (
                report.get('status'), report.get('ready'), len(report.get('components') or [])),
                phase='preflight', ready=bool(report.get('ready')))
            if self._cancelled(run_id):
                self._log(run_id, '扫描在预检后被取消', level='warning', phase='cancelled')
                self.repository.update(run_id, terminal=True, status='cancelled', phase='finished', finished_at=now())
                return
            if not report['ready']:
                self._log(run_id, '预检未通过，扫描停止：%s' % '；'.join(
                    str(item) for item in (report.get('blocking_reasons') or [])), level='warning',
                    phase='blocked')
                self.repository.update(run_id, terminal=True, status=report['status'], phase='blocked',
                                       blocking_reasons=report['blocking_reasons'], finished_at=now(),
                                       result={'status': report['status'], 'candidate_count': 0,
                                               'business_success': False, 'production_eligible': False})
                return
            # Implementations must supply the complete typed contract; no fallback
            # into source PostgreSQL, a cache, proxies or live collection is allowed.
            self.repository.update(run_id, phase='loading')
            self._log(run_id, '开始加载 MongoDB 四层 live 输入（行情/板块/财务/模型）', phase='loading')

            def load_progress(done: int, total: int) -> None:
                self.repository.update(run_id, processed=done, total=total, heartbeat_at=now())
                if done % 500 == 0 or done == total:
                    self._log(run_id, '加载进度 %s/%s' % (done, total), phase='loading',
                              processed=done, total=total)

            context, market, stocks = self.inputs.load(
                request, run_id, self.parameters, cancelled=self._cancel_probe(run_id),
                progress=load_progress)
            self._log(run_id, '输入加载完成：%s 只证券，universe=%s' % (
                len(stocks), context.universe_version), phase='loading', total=len(stocks))
            self.repository.update(run_id, phase='scoring', total=len(stocks), heartbeat_at=now())
            self._log(run_id, '开始评分：0/%s' % len(stocks), phase='scoring', total=len(stocks))

            def progress(done, total, candidate):
                if done % 25 == 0 or done == total:
                    self.repository.update(run_id, processed=done, total=total,
                                           current_security=candidate.security_id,
                                           heartbeat_at=now())
                    self._log(run_id, '评分进度 %s/%s · %s %s' % (
                        done, total, candidate.security_id, candidate.signal),
                        processed=done, total=total, security_id=candidate.security_id,
                        signal=candidate.signal)

            result = self.scanner.run(
                context, market, stocks, cancelled=lambda: self._cancelled(run_id), progress=progress)
            if self._cancelled(run_id) and result.status != 'cancelled':
                result.status = 'cancelled'
                result.errors.append('cancelled before result admission')
                for candidate in result.candidates:
                    candidate.signal, candidate.capacity_pass = 'skip', False
            payload = result.to_dict()
            model_source = getattr(self.inputs, 'model_source', None)
            if model_source is not None and hasattr(model_source, 'manifest'):
                try:
                    model_manifest = model_source.manifest
                    payload['model_version'] = model_manifest.get('model_version')
                    payload['model_artifact_sha256'] = model_manifest.get('artifact_sha256')
                    payload['calibration_version'] = (model_manifest.get('calibration') or {}).get('version')
                except Exception:
                    logger.exception('could not attach model lineage to run %s', run_id)
            self.repository.save_result(run_id, payload)
            counts: dict[str, int] = {}
            for candidate in result.candidates:
                counts[candidate.signal] = counts.get(candidate.signal, 0) + 1
            self._log(run_id, '扫描结束：status=%s buy=%s watch=%s skip=%s' % (
                result.status, counts.get('buy', 0), counts.get('watch', 0), counts.get('skip', 0)),
                phase='finished', status=result.status)
        except InputCancelled as exc:
            logger.info('funnel run %s cancelled during input loading', run_id)
            self._log(run_id, '扫描已取消：%s' % exc, level='warning', phase='cancelled')
            self.repository.finalize(run_id, status='cancelled', error_type='Cancelled',
                                     reason=str(exc))
        except Exception as exc:
            logger.exception('funnel run %s failed', run_id)
            self._log(run_id, '扫描失败：%s: %s' % (type(exc).__name__, exc), level='error', phase='failed')
            self.repository.update(run_id, terminal=True, status='failed', phase='failed',
                                   error_type=type(exc).__name__, error=str(exc),
                                   error_traceback=traceback.format_exc(), finished_at=now())
        finally:
            with self._lock:
                if self._active_run == run_id:
                    self._active_run = None
                    self._active_started = None

    def close(self) -> None:
        self._closed = True
        self._watchdog_stop.set()
        watchdog = self._watchdog
        if watchdog is not None and watchdog.is_alive() and watchdog is not current_thread():
            watchdog.join(timeout=5)
        self.worker.shutdown(wait=True, cancel_futures=False)
        self.http_executor.shutdown(wait=True, cancel_futures=False)
