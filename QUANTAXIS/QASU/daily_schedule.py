"""Daily market-data and funnel-data scheduling: registration only.

The bar job queues one bounded task through ``DailyCollectionManager``. The
project trading-calendar job incrementally updates Mongo base data. Board,
benchmark and financial jobs call the formal QASU funnel job functions. All
registration is opt-in through the backend flag; no job runs at import time.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LOGGER = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")
JOB_ID = 'stock_daily_incremental'
HOURLY_JOB_ID = 'stock_hourly_incremental'
WEEKLY_JOB_ID = 'stock_weekly_incremental'
FUNNEL_BAR_JOB_ID = 'funnel_bars_daily'
BOARD_JOB_ID = 'funnel_board_daily'
BENCHMARK_JOB_ID = 'funnel_benchmark_daily'
FINANCIAL_JOB_ID = 'funnel_financial_daily'
FUNNEL_SCAN_JOB_ID = 'funnel_daily_scan'
FUNNEL_BACKTEST_JOB_ID = 'funnel_backtest_daily'
FUNNEL_PIT_JOB_ID = 'funnel_pit_audit_daily'
CALENDAR_JOB_ID = 'trading_calendar_daily'
INDEX_JOB_ID = 'index_daily_incremental'
VPA_SCAN_JOB_ID = 'vpa_daily_scan'
VPA_HOURLY_SCAN_JOB_ID = 'vpa_hourly_scan'
TREND_SCORES_JOB_ID = 'trend_daily_scores'
HELD_INTRADAY_JOB_ID = 'held_intraday_bars'
INTRADAY_POOL_JOB_ID = 'intraday_pool_collection'
FUNNEL_POSITION_JOB_ID = 'funnel_position_daily'
SIGNAL_DELIVERY_JOB_ID = 'signal_delivery_evening'
SIGNAL_DELIVERY_LATE_JOB_ID = 'signal_delivery_late'
DRAGON_SCAN_JOB_ID = 'dragon_daily_scan'
DRAGON_RUNS = 'dragon_scan_runs'
# Only day/week/hour are scheduled. Minute bars must be triggered manually.
PERIOD_JOB_IDS = {'day': JOB_ID, '60min': HOURLY_JOB_ID, 'week': WEEKLY_JOB_ID}
SUPPORTED_PERIODS = ('1min', '5min', '15min', '30min', '60min', 'day', 'week')
JOB_IDS = (JOB_ID, HOURLY_JOB_ID, WEEKLY_JOB_ID, FUNNEL_BAR_JOB_ID, BOARD_JOB_ID,
           BENCHMARK_JOB_ID, FINANCIAL_JOB_ID, FUNNEL_SCAN_JOB_ID,
           FUNNEL_BACKTEST_JOB_ID, FUNNEL_PIT_JOB_ID,
           HELD_INTRADAY_JOB_ID, INTRADAY_POOL_JOB_ID, FUNNEL_POSITION_JOB_ID,
           CALENDAR_JOB_ID, INDEX_JOB_ID, VPA_SCAN_JOB_ID, VPA_HOURLY_SCAN_JOB_ID,
           TREND_SCORES_JOB_ID,
           SIGNAL_DELIVERY_JOB_ID, SIGNAL_DELIVERY_LATE_JOB_ID,
           DRAGON_SCAN_JOB_ID)
_MANAGER = None
_FUNNEL_BAR_MANAGER = None
_FUNNEL_SCAN_MANAGER = None
_PAPER_SERVICE = None
_VPA_SCANNER = None
_INTRADAY_POOL = None
_TREND_SERVICE = None
_SIGNAL_SERVICE = None
_DRAGON_SCANNER = None


def _environment() -> str:
    """调度读写所用环境，来自启动入口写入的 QUANTAXIS_ENV（未设置即报错）。"""
    from QUANTAXIS.QAUtil.runtime_env import current_environment

    return current_environment()


def attach_manager(manager):
    """Bind the process-local manager used by the persisted bar job entry point."""
    global _MANAGER
    _MANAGER = manager


def attach_intraday_pool(pool):
    """Bind the bounded intraday pool resolver used by the 5-minute job."""
    global _INTRADAY_POOL
    _INTRADAY_POOL = pool


def attach_dragon_scanner(scanner):
    """Bind the mounted dragon scanner used by the daily post-close job."""
    global _DRAGON_SCANNER
    _DRAGON_SCANNER = scanner


def attach_funnel_bar_manager(manager):
    """Bind the process-local manager used by the full funnel bar job."""
    global _FUNNEL_BAR_MANAGER
    _FUNNEL_BAR_MANAGER = manager


def latest_closed_day(database=None, moment: datetime | None = None) -> date:
    """Latest potentially completed trading day, using the project calendar when present."""
    current = moment or datetime.now(SHANGHAI)
    day = current.date() if current.hour >= 15 else current.date() - timedelta(days=1)
    if database is not None:
        environment = _environment()
        try:
            cursor = database.trading_calendar_days.find(
                {"environment": environment, "market": "SH", "date": {"$lte": day.isoformat()}},
                {"_id": 0, "date": 1}, max_time_ms=15000)
            try:
                cursor = cursor.sort("date", -1).limit(1)
            except AttributeError:
                pass
            row = next(iter(cursor), None)
            if row:
                return date.fromisoformat(row["date"])
        except Exception:
            LOGGER.warning("Trading calendar lookup failed; using weekday fallback", exc_info=True)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def build_payload(today, securities, lookback_days=120, period='day'):
    """Return the incremental request for a bounded lookback window ending today."""
    if isinstance(today, datetime) or not isinstance(today, date):
        raise ValueError('today must be a date.')
    if not isinstance(lookback_days, int) or not 0 <= lookback_days <= 3660:
        raise ValueError('lookback_days must be an integer in 0..3660.')
    if isinstance(securities, (str, bytes)) or not isinstance(securities, (list, tuple)):
        raise ValueError('securities must be a list of market:code identities.')
    if not 1 <= len(securities) <= 10000:
        raise ValueError('securities must contain 1..10000 identities.')
    if len(set(securities)) != len(securities):
        raise ValueError('securities must not contain duplicates.')
    if period not in SUPPORTED_PERIODS:
        raise ValueError('period must be one of: ' + ', '.join(SUPPORTED_PERIODS))
    return {
        'start_date': (today - timedelta(days=lookback_days)).isoformat(),
        'end_date': today.isoformat(),
        'mode': 'incremental',
        'period': period,
        'securities': sorted(securities),
    }


def _tdx_security_ids():
    from QUANTAXIS.QAFetch.tdx_daily import TdxDailySource
    source = TdxDailySource(lambda *args, **kwargs: None, lambda: False)
    universe, coverage = source.universe()
    securities = [item['security_id'] for item in universe]
    LOGGER.info('Daily collection TDX universe securities=%s counts=%s',
                len(securities), coverage.get('market_counts'))
    return securities


def submit_period_collection(period='day', lookback_days=120, today=None):
    """Queue one periodic bar collection task and return an explicit outcome."""
    if period not in SUPPORTED_PERIODS:
        raise ValueError('period must be one of: ' + ', '.join(SUPPORTED_PERIODS))
    if _MANAGER is None:
        LOGGER.error('%s collection job has no manager in this process; nothing was queued.',
                     period)
        return {'status': 'unavailable', 'reason': 'collection manager not attached'}
    from QUANTAXIS.QASU.collection_repository import TaskConflict

    try:
        securities = _tdx_security_ids()
    except Exception as exc:
        LOGGER.exception('%s collection TDX universe failed', period)
        return {'status': 'unavailable',
                'reason': f'TDX universe failed: {type(exc).__name__}: {exc}'}
    if not 1 <= len(securities) <= 10000:
        return {'status': 'unavailable',
                'reason': f'{len(securities)} verified TDX securities'}
    payload = build_payload(today or latest_closed_day(
        getattr(getattr(_MANAGER, 'repository', None), 'db', None)), securities,
        lookback_days, period)
    try:
        task = _MANAGER.submit(payload)
    except TaskConflict as exc:
        LOGGER.warning('%s collection skipped; another task is active: %s', period, exc)
        return {'status': 'skipped', 'reason': str(exc)}
    LOGGER.info('%s collection queued task=%s window=%s..%s mode=%s',
                period, task.get('task_id'), payload['start_date'],
                payload['end_date'], payload['mode'])
    return {'status': 'queued', 'task_id': task.get('task_id'),
            'securities': len(securities), 'period': period}


def submit_daily_collection(lookback_days=120, today=None):
    """Queue the weekday daily incremental collection."""
    return submit_period_collection('day', lookback_days, today)


def submit_hourly_collection(lookback_days=60, today=None):
    """Queue the weekday 60-minute incremental collection (never 1/5/15/30min)."""
    return submit_period_collection('60min', lookback_days, today)


def submit_weekly_collection(lookback_days=30, today=None):
    """Queue the weekday weekly incremental collection."""
    return submit_period_collection('week', lookback_days, today)


def attach_funnel_scan_manager(manager):
    """Bind the funnel task manager used by the post-collection daily scan job."""
    global _FUNNEL_SCAN_MANAGER
    _FUNNEL_SCAN_MANAGER = manager
    LOGGER.info('Funnel daily scan manager attached')


def attach_paper_service(service):
    """Bind the funnel paper-position service used by intraday bar/monitor jobs."""
    global _PAPER_SERVICE
    _PAPER_SERVICE = service
    LOGGER.info('Funnel paper position service attached')


def submit_daily_funnel_scan(budget_yuan: str | None = None):
    """Queue one funnel scan for the latest complete snapshot, idempotently.

    The job only scans when the latest completed snapshot is the latest closed
    trading day; a stale snapshot is reported instead of silently rescanning old
    data.  An existing completed/partial run for the same as-of date is skipped.
    """
    manager = _FUNNEL_SCAN_MANAGER
    if manager is None:
        LOGGER.error('Funnel daily scan has no manager in this process; nothing was queued.')
        return {'status': 'unavailable', 'reason': 'funnel scan manager not attached'}
    try:
        defaults = manager.inputs.defaults()
    except Exception as exc:
        LOGGER.exception('Funnel daily scan could not read snapshot defaults')
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
    as_of = defaults.get('as_of_date')
    target = defaults.get('target_date')
    if not as_of or not target:
        return {'status': 'unavailable', 'reason': 'no complete funnel bar snapshot available'}
    database = getattr(getattr(manager, 'repository', None), 'db', None)
    if database is None:
        return {'status': 'unavailable', 'reason': 'funnel repository database not available'}
    closed_day = latest_closed_day(database)
    if as_of < closed_day.isoformat():
        LOGGER.warning('Funnel daily scan skipped: snapshot %s is older than closed day %s',
                       as_of, closed_day.isoformat())
        return {'status': 'stale', 'as_of_date': as_of,
                'latest_closed_day': closed_day.isoformat(),
                'reason': 'latest funnel snapshot is older than the latest closed trading day'}
    existing = database.funnel_scan_runs.find_one(
        {'environment': _environment(), 'parameters.as_of_date': as_of,
         'status': {'$in': ['completed', 'partial']}},
        {'_id': 1, 'run_id': 1}, max_time_ms=15000)
    if existing is not None:
        return {'status': 'skipped', 'as_of_date': as_of,
                'reason': 'a completed/partial run for this as-of date already exists',
                'run_id': existing.get('run_id')}
    conflict_type: type[BaseException] = RuntimeError
    try:
        from QUANTAXIS.QAStrategy.funnel.tasks import ScanConflict as conflict_type
    except Exception:  # isolated scheduler tests stub the application packages
        pass
    payload = {'as_of_date': as_of, 'target_date': target,
               'budget_yuan': str(budget_yuan or os.getenv('QA_FUNNEL_DAILY_BUDGET', '100000'))}
    try:
        task = manager.submit(payload)
    except (conflict_type, RuntimeError) as exc:
        LOGGER.warning('Funnel daily scan skipped; another run is active: %s', exc)
        return {'status': 'skipped', 'reason': str(exc)}
    except Exception as exc:
        LOGGER.exception('Funnel daily scan submission failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    LOGGER.info('Funnel daily scan queued run=%s as_of=%s target=%s budget=%s',
                task.get('run_id'), as_of, target, payload['budget_yuan'])
    return {'status': 'queued', 'run_id': task.get('run_id'), 'as_of_date': as_of,
            'target_date': target, 'budget_yuan': payload['budget_yuan']}


def submit_daily_funnel_backtest():
    """Refresh matured forward outcomes for recent funnel runs (read-only market data)."""
    manager = _FUNNEL_SCAN_MANAGER
    if manager is None:
        LOGGER.error('Funnel backtest job has no manager; nothing was evaluated.')
        return {'status': 'unavailable', 'reason': 'funnel scan manager not attached'}
    database = getattr(getattr(manager, 'repository', None), 'db', None)
    if database is None:
        return {'status': 'unavailable', 'reason': 'funnel repository database not available'}
    try:
        from QUANTAXIS.QAFetch.funnel.outcomes import OutcomeSource
        from QUANTAXIS.QASU.funnel.backtest_repository import BacktestRepository
        from QUANTAXIS.QAStrategy.funnel.backtest import ForwardOutcomeRunner, summarize
        since = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
        recent = list(database.funnel_scan_runs.find(
            {'environment': _environment(), 'status': {'$in': ['completed', 'partial']},
             'created_at': {'$gte': since}},
            {'_id': 0, 'run_id': 1, 'parameters': 1, 'created_at': 1,
             'parameter_version': 1, 'result.model_version': 1,
             'result.candidate_count': 1}, max_time_ms=15000))
        selected: dict[str, dict] = {}
        for run in recent:
            count = int((run.get('result') or {}).get('candidate_count') or 0)
            if not count:
                count = int(database.funnel_scan_candidates.count_documents(
                    {'run_id': run['run_id'], 'environment': _environment()}))
            if count < 1000:
                continue
            as_of = str((run.get('parameters') or {}).get('as_of_date') or '')
            current = selected.get(as_of)
            if current is None or (count, str(run.get('created_at'))) > (
                    int((current.get('result') or {}).get('candidate_count') or 0),
                    str(current.get('created_at'))):
                selected[as_of] = run
        runs = sorted(selected.values(), key=lambda item: str(item.get('created_at')))
        from QUANTAXIS.QAFetch.funnel.pit import PitAuditor
        from QUANTAXIS.QASU.funnel.pit_repository import PitAuditRepository
        auditor = PitAuditor(database)
        pit_repository = PitAuditRepository(database)
        pit_repository.initialize()
        runner = ForwardOutcomeRunner(OutcomeSource(database),
                                      pit_audit=auditor.audit_run, require_pit=True)
        trades = []
        skipped = []
        for run in runs:
            audit = auditor.audit_run(run['run_id'])
            pit_repository.upsert(audit)
            if not audit.get('ready'):
                skipped.append({'run_id': run['run_id'], 'as_of_date': audit.get('as_of_date'),
                                'blocking_reasons': audit.get('blocking_reasons')})
                continue
            candidates = list(database.funnel_scan_candidates.find(
                {'run_id': run['run_id'], 'environment': _environment(),
                 'signal': {'$in': ['buy', 'watch']}},
                {'_id': 0, 'security_id': 1, 'name': 1, 'signal': 1, 'sector': 1,
                 'details': 1}, max_time_ms=30000))
            trades.extend(runner.evaluate_run(run, candidates))
        repository = BacktestRepository(database)
        repository.initialize()
        if trades:
            repository.upsert_trades(trades)
        summary = summarize(trades)
        repository.record_refresh({'scope': 'daily', 'runs': len(runs),
                                   'pit_skipped': skipped, 'summary': summary})
        LOGGER.info('Funnel backtest refreshed runs=%s rows=%s matured=%s skipped=%s',
                    len(runs), len(trades), summary.get('matured_rows'), len(skipped))
        return {'status': 'completed', 'runs': len(runs), 'rows': len(trades),
                'matured_rows': summary.get('matured_rows'), 'pending': summary.get('pending'),
                'pit_skipped': skipped}
    except Exception as exc:
        LOGGER.exception('Funnel backtest refresh failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}


def submit_daily_pit_audit():
    """Audit today's closed trading day and recent runs for strict PIT readiness."""
    manager = _FUNNEL_SCAN_MANAGER
    database = getattr(getattr(manager, 'repository', None), 'db', None)
    if database is None:
        return {'status': 'unavailable', 'reason': 'funnel repository database not available'}
    try:
        from QUANTAXIS.QAFetch.funnel.pit import PitAuditor
        from QUANTAXIS.QASU.funnel.pit_repository import PitAuditRepository
        auditor = PitAuditor(database)
        repository = PitAuditRepository(database)
        repository.initialize()
        as_of = latest_closed_day(database).isoformat()
        audits = [auditor.audit(as_of)]
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        for run in database.funnel_scan_runs.find(
                {'environment': _environment(), 'status': {'$in': ['completed', 'partial']},
                 'created_at': {'$gte': since}}, {'_id': 0, 'run_id': 1}, max_time_ms=15000):
            audits.append(auditor.audit_run(run['run_id']))
        for audit in audits:
            repository.upsert(audit)
        blocking = [item for item in audits if not item.get('ready')]
        LOGGER.info('Funnel PIT audit as_of=%s audits=%s blocking=%s',
                    as_of, len(audits), len(blocking))
        return {'status': 'completed', 'as_of_date': as_of,
                'audits': len(audits), 'blocking': len(blocking),
                'blocking_runs': [item.get('run_id') for item in blocking]}
    except Exception as exc:
        LOGGER.exception('Funnel PIT audit failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}


def _intraday_lookback_start(database, days: int) -> str:
    today = datetime.now(SHANGHAI).date().isoformat()
    rows = list(database.trading_calendar_days.find(
        {'environment': _environment(), 'market': 'SH', 'date': {'$lte': today}},
        {'_id': 0, 'date': 1}, max_time_ms=15000).sort('date', -1).limit(max(1, days)))
    if len(rows) >= days:
        return str(rows[-1]['date'])
    return (datetime.now(SHANGHAI).date() - timedelta(days=days * 2)).isoformat()


def submit_held_intraday_bars(force: bool = False):
    """Update 15/30/60-minute bars for held securities during A-share sessions."""
    manager, service = _MANAGER, _PAPER_SERVICE
    if manager is None or service is None:
        return {'status': 'unavailable', 'reason': 'collection manager or paper service not attached'}
    current = datetime.now(SHANGHAI)
    clock = current.strftime('%H:%M')
    if not force:
        if current.weekday() >= 5:
            return {'status': 'skipped', 'reason': 'weekend'}
        in_session = ('09:30' <= clock <= '11:30') or ('13:00' <= clock <= '15:00')
        if not in_session:
            return {'status': 'skipped', 'reason': 'outside trading session', 'time': clock}
        if (current.hour == 9 and current.minute < 45) or (current.hour == 13 and current.minute < 15):
            return {'status': 'skipped', 'reason': 'first completed bar not available', 'time': clock}
    levels = ['15min', '30min', '60min'] if force else ['15min']
    if not force and current.minute in (0, 30) and clock not in ('09:30', '13:00'):
        levels.append('30min')
    if not force and clock in ('10:30', '11:30', '14:00', '15:00'):
        levels.append('60min')
    try:
        securities = service.held_securities()
    except Exception as exc:
        LOGGER.exception('Held-security lookup failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    if not securities:
        return {'status': 'skipped', 'reason': 'no held securities', 'levels': levels}
    from QUANTAXIS.QASU.collection_repository import TaskConflict
    database = getattr(getattr(manager, 'repository', None), 'db', None)
    today = current.date().isoformat()
    submitted = []
    skipped = []
    for level in levels:
        marker_id = f'{today}:{level}'
        first_today = database.funnel_intraday_backfill.find_one({'_id': marker_id}) is None
        lookback = 60 if first_today else (5 if level == '15min' else 20)
        payload = {
            'start_date': _intraday_lookback_start(database, lookback),
            'end_date': today, 'mode': 'incremental', 'period': level,
            'securities': securities,
        }
        try:
            task = manager.submit(payload)
            submitted.append({'period': level, 'task_id': task.get('task_id'),
                              'securities': len(securities), 'lookback_days': lookback})
            database.funnel_intraday_backfill.update_one(
                {'_id': marker_id}, {'$set': {'date': today, 'period': level,
                                              'submitted_at': datetime.now(timezone.utc).isoformat()}},
                upsert=True)
        except TaskConflict as exc:
            skipped.append({'period': level, 'reason': str(exc)})
        except Exception as exc:
            LOGGER.exception('Held intraday %s submit failed', level)
            skipped.append({'period': level, 'reason': f'{type(exc).__name__}: {exc}'})
    try:
        monitor = service.monitor()
    except Exception as exc:
        LOGGER.exception('Funnel position monitor failed')
        monitor = {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    return {'status': 'completed', 'time': clock, 'levels': levels,
            'submitted': submitted, 'skipped': skipped, 'monitor': monitor}


def submit_funnel_position_monitor():
    """Daily fallback: monitor pending/open funnel_paper tasks after collection."""
    service = _PAPER_SERVICE
    if service is None:
        return {'status': 'unavailable', 'reason': 'paper service not attached'}
    try:
        return {'status': 'completed', **service.monitor()}
    except Exception as exc:
        LOGGER.exception('Funnel daily position monitor failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}


def attach_signal_service(service):
    """Bind the process-local signal delivery service used by scheduled delivery."""
    global _SIGNAL_SERVICE
    _SIGNAL_SERVICE = service


def submit_signal_delivery():
    """Collect and deliver signal messages after the daily scans (idempotent)."""
    if _SIGNAL_SERVICE is None:
        LOGGER.error('Signal delivery job has no service in this process; nothing was delivered.')
        return {'status': 'unavailable', 'reason': 'signal service not attached'}
    try:
        return _SIGNAL_SERVICE.deliver(trigger='schedule')
    except Exception as exc:
        LOGGER.exception('Signal delivery failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}


def register_signal_delivery(scheduler, service):
    """Register weekday signal delivery after funnel/VPA scans (idempotent)."""
    from apscheduler.triggers.cron import CronTrigger

    attach_signal_service(service)
    scheduler.add_job(
        submit_signal_delivery,
        CronTrigger(day_of_week='mon-fri', hour=18, minute=20,
                    timezone='Asia/Shanghai'),
        id=SIGNAL_DELIVERY_JOB_ID,
        name='signal message delivery (chan/vpa/risk/funnel)',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    return scheduler.add_job(
        submit_signal_delivery,
        CronTrigger(day_of_week='mon-fri', hour=21, minute=40,
                    timezone='Asia/Shanghai'),
        id=SIGNAL_DELIVERY_LATE_JOB_ID,
        name='signal message delivery (late scans)',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )


def attach_vpa_scanner(scanner):
    """Bind the VPA daily scanner used by the post-collection scan job."""
    global _VPA_SCANNER
    _VPA_SCANNER = scanner


def submit_daily_vpa_scan():
    """Run the VPA daily scan once after the full-market collection is terminal."""
    if _VPA_SCANNER is None:
        LOGGER.error('VPA scan job has no scanner in this process; nothing was queued.')
        return {'status': 'unavailable', 'reason': 'VPA scanner not attached'}
    try:
        receipt = _VPA_SCANNER.run_if_due('day')
    except Exception as exc:
        LOGGER.exception('VPA daily scan failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    LOGGER.info('VPA daily scan %s', receipt)
    return receipt


def submit_hourly_vpa_scan():
    """Run the VPA 60-minute scan once after the full-market hourly collection is terminal."""
    if _VPA_SCANNER is None:
        LOGGER.error('VPA hourly scan job has no scanner in this process; nothing was queued.')
        return {'status': 'unavailable', 'reason': 'VPA scanner not attached'}
    try:
        receipt = _VPA_SCANNER.run_if_due('60min')
    except Exception as exc:
        LOGGER.exception('VPA hourly scan failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    LOGGER.info('VPA hourly scan %s', receipt)
    return receipt


def attach_trend_service(service):
    """Bind the trend ranking service used by the post-collection daily job."""
    global _TREND_SERVICE
    _TREND_SERVICE = service


def submit_daily_trend_scores():
    """Run the trend ranking once after the full-market daily collection is ready."""
    if _TREND_SERVICE is None:
        LOGGER.error('Trend ranking job has no service in this process; nothing was queued.')
        return {'status': 'unavailable', 'reason': 'trend service not attached'}
    try:
        receipt = _TREND_SERVICE.run_if_due()
    except Exception as exc:
        LOGGER.exception('Trend ranking job failed')
        return {'status': 'failed', 'error_type': type(exc).__name__, 'error': str(exc)}
    LOGGER.info('Trend ranking job %s', receipt)
    return receipt


def submit_funnel_bars():
    """Queue a full rolling 420-day funnel bar snapshot."""
    if _FUNNEL_BAR_MANAGER is None:
        LOGGER.error('Funnel bar job has no manager; nothing was queued.')
        return {'status': 'unavailable', 'reason': 'funnel bar manager not attached'}
    from QUANTAXIS.QASU.collection_repository import TaskConflict
    try:
        securities = _tdx_security_ids()
    except Exception as exc:
        LOGGER.exception('Funnel bar TDX universe failed')
        return {'status': 'unavailable',
                'reason': f'TDX universe failed: {type(exc).__name__}: {exc}'}
    if not 1 <= len(securities) <= 10000:
        return {'status': 'unavailable',
                'reason': f'{len(securities)} verified TDX securities'}
    today = datetime.now(SHANGHAI).date()
    payload = {
        'start_date': (today - timedelta(days=420)).isoformat(),
        'end_date': today.isoformat(),
        'securities': sorted(securities),
    }
    try:
        task = _FUNNEL_BAR_MANAGER.submit(payload)
    except TaskConflict as exc:
        LOGGER.warning('Funnel bar job skipped; another task is active: %s', exc)
        return {'status': 'skipped', 'reason': str(exc)}
    LOGGER.info('Funnel bar job queued task=%s window=%s..%s securities=%s',
                task.get('task_id'), payload['start_date'], payload['end_date'],
                len(securities))
    return {'status': 'queued', 'task_id': task.get('task_id'),
            'securities': len(securities)}


def submit_trading_calendar_refresh():
    """Daily incremental refresh of the Mongo trading calendar.

    AKShare returns the full calendar; the repository only upserts the recent
    overlap window and rebuilds metadata for affected years. No JSON files are
    written. If AKShare is unavailable, the job reports unavailable and leaves
    the last verified Mongo calendar untouched.
    """
    if _MANAGER is None:
        LOGGER.error('Calendar refresh job has no collection manager; nothing was refreshed.')
        return {'status': 'unavailable', 'reason': 'collection manager not attached'}
    database = getattr(getattr(_MANAGER, 'repository', None), 'db', None)
    if database is None:
        return {'status': 'unavailable', 'reason': 'Mongo database not available on manager'}
    from QUANTAXIS.QAFetch.trading_calendar_refresh import fetch_akshare_trade_dates
    from QUANTAXIS.QASU.trading_calendar import TradingCalendarRepository
    try:
        dates = fetch_akshare_trade_dates()
    except Exception as exc:
        LOGGER.exception('Calendar refresh source unavailable')
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
    try:
        result = TradingCalendarRepository(database).upsert_incremental(
            dates, source_kind='akshare_tool_trade_date_hist_sina')
    except Exception as exc:
        LOGGER.exception('Calendar refresh write/readback failed')
        return {'status': 'failed', 'reason': f'{type(exc).__name__}: {exc}'}
    LOGGER.info('Calendar refresh %s: %s', result.get('mode'), result)
    return result


def submit_index_daily(lookback_days=30, today=None):
    """Append the four headline index daily bars from TDX (insert-only)."""
    if _MANAGER is None:
        LOGGER.error('Index daily job has no collection manager; nothing was written.')
        return {'status': 'unavailable', 'reason': 'collection manager not attached'}
    database = getattr(getattr(_MANAGER, 'repository', None), 'db', None)
    if database is None:
        return {'status': 'unavailable', 'reason': 'Mongo database not available on manager'}
    if not isinstance(lookback_days, int) or not 0 <= lookback_days <= 3660:
        raise ValueError('lookback_days must be an integer in 0..3660.')
    from QUANTAXIS.QAFetch.tdx_index import fetch_index_day
    from QUANTAXIS.QASU.index_daily import IndexDailyRepository

    end = today or datetime.now(SHANGHAI).date()
    if isinstance(end, datetime):
        end = end.date()
    start = end - timedelta(days=lookback_days)
    try:
        rows, coverage = fetch_index_day(start=start.isoformat(), end=end.isoformat())
    except Exception as exc:
        LOGGER.exception('Index daily source unavailable')
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
    try:
        receipt = IndexDailyRepository(database).upsert(rows)
    except Exception as exc:
        LOGGER.exception('Index daily write/readback failed')
        return {'status': 'failed', 'reason': f'{type(exc).__name__}: {exc}'}
    LOGGER.info('Index daily %s..%s %s', start, end, receipt)
    return {'status': 'completed', **receipt}


def submit_funnel_board_data():
    from QUANTAXIS.QASU.funnel.daily_jobs import collect_board_data_job
    return collect_board_data_job()


def submit_funnel_benchmark():
    from QUANTAXIS.QASU.funnel.daily_jobs import collect_benchmark_job
    return collect_benchmark_job()


def submit_funnel_financial():
    from QUANTAXIS.QASU.funnel.daily_jobs import collect_financial_job
    return collect_financial_job()


def register_trading_calendar(scheduler, manager):
    """Register only the project-level calendar refresh job."""
    from apscheduler.triggers.cron import CronTrigger

    attach_manager(manager)
    return scheduler.add_job(
        submit_trading_calendar_refresh,
        CronTrigger(day_of_week='mon-fri', hour=8, minute=35,
                    timezone='Asia/Shanghai'),
        id=CALENDAR_JOB_ID, name='project trading-calendar incremental refresh',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )


def register_vpa_scan(scheduler, scanner):
    """Register post-collection VPA daily and 60-minute scans (idempotent retries)."""
    from apscheduler.triggers.cron import CronTrigger

    attach_vpa_scanner(scanner)
    # 60 分钟复权因子来自 canonical 日线快照：funnel_bars_daily 在 16:45 才重建
    # 当日 QFQ，15:30/16:30 的扫描必然拿到 “daily QFQ factor missing for <as_of>”
    # 而把全市场记成 unavailable。扫描窗口从 17:00 起，排在重建之后。
    scheduler.add_job(
        submit_hourly_vpa_scan,
        CronTrigger(day_of_week='mon-fri', hour='17-23', minute='*/30',
                    timezone='Asia/Shanghai'),
        id=VPA_HOURLY_SCAN_JOB_ID, name='VPA 60-minute scan after hourly collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    return scheduler.add_job(
        submit_daily_vpa_scan,
        CronTrigger(day_of_week='mon-fri', hour='20-23', minute='*/30',
                    timezone='Asia/Shanghai'),
        id=VPA_SCAN_JOB_ID, name='VPA daily scan after market collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )


def submit_dragon_scan():
    """Run one post-close dragon scan for the latest closed trading day (idempotent)."""
    scanner = _DRAGON_SCANNER
    if scanner is None:
        return {'status': 'unavailable', 'reason': 'dragon scanner not attached'}
    repository = getattr(scanner, 'repository', None)
    source = getattr(scanner, 'source', None)
    # pymongo 的 Database 不支持布尔判断（or 会抛 NotImplementedError），必须显式比较 None。
    database = getattr(source, 'db', None)
    if database is None:
        database = getattr(repository, 'db', None)
    if repository is None or database is None:
        return {'status': 'unavailable', 'reason': 'dragon repository/database not attached'}
    as_of = latest_closed_day(database).isoformat()
    existing = database[DRAGON_RUNS].find_one(
        {'environment': _environment(), 'as_of': as_of,
         'status': {'$in': ['completed', 'partial']}},
        {'_id': 1, 'run_id': 1}, max_time_ms=15000)
    if existing:
        return {'status': 'skipped', 'reason': 'already completed for as_of',
                'as_of': as_of, 'run_id': existing.get('run_id')}
    from uuid import uuid4

    from QUANTAXIS.QAStrategy.dragon.contracts import DragonUnavailable, ScanRequest

    run_id = uuid4().hex
    task = {
        'run_id': run_id, 'status': 'queued', 'phase': 'queued', 'scope': 'all',
        'as_of': as_of, 'candidate_count': 0, 'event_count': 0, 'diagnostics': [],
        'source': 'scheduler',
    }
    _, created = repository.create_run(task)
    if not created:
        return {'status': 'skipped', 'reason': 'run_id conflict', 'run_id': run_id}
    try:
        repository.update_run(run_id, {'status': 'running', 'phase': 'scan'})
        scanner.scan(ScanRequest(scope='all', as_of=as_of), run_id=run_id)
        repository.update_run(run_id, {'finished_at': datetime.now(timezone.utc).isoformat()})
    except DragonUnavailable as exc:
        LOGGER.warning('dragon scan run=%s unavailable: %s', run_id, exc)
        repository.update_run(run_id, {'status': 'unavailable', 'phase': 'unavailable',
                                       'error': str(exc),
                                       'finished_at': datetime.now(timezone.utc).isoformat()})
        return {'status': 'unavailable', 'run_id': run_id, 'as_of': as_of, 'reason': str(exc)}
    except Exception as exc:  # noqa: BLE001 - 失败入库并记录，不隐藏
        LOGGER.exception('dragon scan run=%s failed', run_id)
        repository.update_run(run_id, {'status': 'failed', 'phase': 'failed',
                                       'error_type': type(exc).__name__, 'error': str(exc),
                                       'finished_at': datetime.now(timezone.utc).isoformat()})
        return {'status': 'failed', 'run_id': run_id, 'as_of': as_of, 'error': str(exc)}
    return {'status': 'completed', 'run_id': run_id, 'as_of': as_of}


def register_dragon_scan(scheduler, scanner):
    """Register the post-close dragon scan window (weekdays 18:45-23:45, every 30 min)."""
    from apscheduler.triggers.cron import CronTrigger

    attach_dragon_scanner(scanner)
    return scheduler.add_job(
        submit_dragon_scan,
        CronTrigger(day_of_week='mon-fri', hour='18-23', minute='15,45',
                    timezone='Asia/Shanghai'),
        id=DRAGON_SCAN_JOB_ID, name='dragon daily scan after market collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )


def register_trend_scores(scheduler, service):
    """Register the post-collection trend ranking job.

    The job polls every 30 minutes from 18:00 to 23:59; it runs only after the
    daily collection is terminal and canonical QFQ coverage reaches 90%, then
    skips the remaining polls for the same as-of date.
    """
    from apscheduler.triggers.cron import CronTrigger

    attach_trend_service(service)
    return scheduler.add_job(
        submit_daily_trend_scores,
        CronTrigger(day_of_week='mon-fri', hour='18-23', minute='*/30',
                    timezone='Asia/Shanghai'),
        id=TREND_SCORES_JOB_ID, name='trend ranking after daily collection (idempotent)',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )


def register_daily_collection(scheduler, manager, hour=16, minute=10, lookback_days=120):
    """Persist weekday cron jobs in the scheduler's configured job store."""
    from apscheduler.triggers.cron import CronTrigger

    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError('hour/minute out of range.')
    attach_manager(manager)
    job = scheduler.add_job(
        submit_daily_collection,
        CronTrigger(day_of_week='mon-fri', hour=hour, minute=minute,
                    timezone='Asia/Shanghai'),
        args=(lookback_days,), id=JOB_ID, name='stock daily incremental collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_hourly_collection,
        CronTrigger(day_of_week='mon-fri', hour=15, minute=10,
                    timezone='Asia/Shanghai'),
        args=(60,), id=HOURLY_JOB_ID, name='stock 60-minute incremental collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_weekly_collection,
        CronTrigger(day_of_week='mon-fri', hour=15, minute=20,
                    timezone='Asia/Shanghai'),
        args=(30,), id=WEEKLY_JOB_ID, name='stock weekly incremental collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    register_trading_calendar(scheduler, manager)
    scheduler.add_job(
        submit_index_daily,
        CronTrigger(day_of_week='mon-fri', hour=16, minute=40,
                    timezone='Asia/Shanghai'),
        args=(30,), id=INDEX_JOB_ID, name='index daily incremental collection (TDX)',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_funnel_bars,
        CronTrigger(day_of_week='mon-fri', hour=16, minute=45,
                    timezone='Asia/Shanghai'),
        id=FUNNEL_BAR_JOB_ID, name='funnel RAW/QFQ 420-day snapshot',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_funnel_board_data,
        CronTrigger(day_of_week='mon-fri', hour=16, minute=20,
                    timezone='Asia/Shanghai'),
        id=BOARD_JOB_ID, name='funnel board definitions/members/flow',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_funnel_benchmark,
        CronTrigger(day_of_week='mon-fri', hour=16, minute=25,
                    timezone='Asia/Shanghai'),
        id=BENCHMARK_JOB_ID, name='funnel Tencent benchmark',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_funnel_financial,
        CronTrigger(day_of_week='mon-fri', hour=16, minute=30,
                    timezone='Asia/Shanghai'),
        id=FINANCIAL_JOB_ID, name='funnel TDX financial reports',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_daily_funnel_scan,
        CronTrigger(day_of_week='mon-fri', hour='17-23', minute='*/30',
                    timezone='Asia/Shanghai'),
        id=FUNNEL_SCAN_JOB_ID, name='funnel daily scan after collection (idempotent)',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_daily_funnel_backtest,
        CronTrigger(day_of_week='mon-fri', hour=19, minute=30,
                    timezone='Asia/Shanghai'),
        id=FUNNEL_BACKTEST_JOB_ID, name='funnel forward-outcome refresh',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_daily_pit_audit,
        CronTrigger(day_of_week='mon-fri', hour=17, minute=30,
                    timezone='Asia/Shanghai'),
        id=FUNNEL_PIT_JOB_ID, name='funnel strict-PIT data audit',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    scheduler.add_job(
        submit_held_intraday_bars,
        CronTrigger(day_of_week='mon-fri', hour='9-11,13-15', minute='*/15',
                    timezone='Asia/Shanghai'),
        id=HELD_INTRADAY_JOB_ID, name='held securities 15/30/60-minute bars',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=600,
    )
    scheduler.add_job(
        submit_funnel_position_monitor,
        CronTrigger(day_of_week='mon-fri', hour=17, minute=45,
                    timezone='Asia/Shanghai'),
        id=FUNNEL_POSITION_JOB_ID, name='funnel paper position daily monitor',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600,
    )
    LOGGER.info('Registered jobs %s; calendar 08:35, daily %02d:%02d, '
                'hourly 15:10, weekly 15:20, index daily 16:40, funnel bars 16:45, '
                'board 16:20, benchmark 16:25, financial 16:30, PIT audit 17:30, '
                'funnel scan 17:00-23:30 every 30 min, backtest 19:30, '
                'held 15/30/60 bars every 15 min in session, position monitor 17:45 '
                'Asia/Shanghai. Full-market minute bars remain manual.', JOB_IDS, hour, minute)
    return job


def unregister_daily_collection(scheduler, *, include_calendar: bool = True):
    """Remove persisted jobs; the project calendar can remain base infrastructure."""
    from apscheduler.jobstores.base import JobLookupError

    removed = False
    for job_id in JOB_IDS:
        if job_id == CALENDAR_JOB_ID and not include_calendar:
            continue
        if scheduler.get_job(job_id) is None:
            continue
        try:
            scheduler.remove_job(job_id)
            removed = True
        except JobLookupError:
            continue
    if removed:
        LOGGER.info('Removed persisted funnel/daily jobs because the flag is off.')
    return removed


def _calendar_trading_day(database, environment: str, day: date) -> bool | None:
    """True/False from the Mongo calendar; None when the calendar cannot answer."""
    from QUANTAXIS.QAFetch.trading_calendar import CalendarUnavailable, MongoTradingCalendar

    try:
        return MongoTradingCalendar(database, environment=environment).is_trading_day('SH', day)
    except CalendarUnavailable:
        return None


def submit_intraday_pool_collection(force: bool = False):
    """Collect 5-minute bars for the bounded intraday pool during sessions."""
    manager, pool = _MANAGER, _INTRADAY_POOL
    if manager is None or pool is None:
        return {'status': 'unavailable',
                'reason': 'collection manager or intraday pool not attached'}
    current = datetime.now(SHANGHAI)
    clock = current.strftime('%H:%M')
    if not force:
        if current.weekday() >= 5:
            return {'status': 'skipped', 'reason': 'weekend'}
        in_session = ('09:35' <= clock <= '11:30') or ('13:05' <= clock <= '15:00')
        if not in_session:
            return {'status': 'skipped', 'reason': 'outside trading session', 'time': clock}
        verdict = _calendar_trading_day(pool.database, manager.environment, current.date())
        if verdict is None:
            return {'status': 'unavailable', 'reason': 'trading calendar does not cover date',
                    'date': current.date().isoformat()}
        if verdict is False:
            return {'status': 'skipped', 'reason': 'non-trading day',
                    'date': current.date().isoformat()}
    resolved = pool.resolve()
    securities = resolved.get('securities') or []
    if not securities:
        return {'status': 'skipped', 'reason': 'empty intraday pool',
                'counts': resolved.get('counts'), 'errors': resolved.get('errors')}
    payload = {
        'start_date': current.date().isoformat(),
        'end_date': current.date().isoformat(),
        'mode': 'incremental',
        'period': '5min',
        'scope': 'specified',
        'securities': securities,
    }
    from QUANTAXIS.QASU.collection_repository import TaskConflict

    try:
        task = manager.submit(payload)
    except TaskConflict as exc:
        LOGGER.warning('intraday pool collection skipped; another task is active: %s', exc)
        return {'status': 'skipped', 'reason': str(exc),
                'counts': resolved.get('counts')}
    LOGGER.info('intraday pool collection queued task=%s securities=%s truncated=%s',
                task.get('task_id'), len(securities), resolved.get('truncated'))
    return {'status': 'queued', 'task_id': task.get('task_id'),
            'time': clock, 'count': len(securities),
            'counts': resolved.get('counts'),
            'truncated': resolved.get('truncated'),
            'errors': resolved.get('errors')}


def register_intraday_pool_collection(scheduler, manager, pool):
    """Register the weekday 5-minute intraday pool collection (idempotent)."""
    from apscheduler.triggers.cron import CronTrigger

    attach_manager(manager)
    attach_intraday_pool(pool)
    return scheduler.add_job(
        submit_intraday_pool_collection,
        CronTrigger(day_of_week='mon-fri', hour='9-11,13-15', minute='*/5',
                    timezone='Asia/Shanghai'),
        id=INTRADAY_POOL_JOB_ID, name='intraday watch-pool 5-minute collection',
        replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=120,
    )
