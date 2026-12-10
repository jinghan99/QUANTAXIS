"""Scheduling entry contract.

The module is loaded by path so importing it does not pull in QUANTAXIS packages
and their import-time database side effects. The repository module is replaced by
a stub that only supplies ``TaskConflict`` (the conflict type, not the behaviour
under test). Cases that need the real apscheduler package are skipped when it is
unavailable.
"""
import importlib.util
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / 'QUANTAXIS/QASU/daily_schedule.py'
STUBBED = ('QUANTAXIS', 'QUANTAXIS.QASU', 'QUANTAXIS.QASU.collection_repository',
           'QUANTAXIS.QAUtil', 'QUANTAXIS.QAUtil.runtime_env')
RUNTIME_ENV_PATH = Path(__file__).resolve().parents[1] / 'QUANTAXIS/QAUtil/runtime_env.py'
SECURITIES = ['SH:600000', 'SZ:000001']

try:
    import apscheduler  # noqa: F401
    HAS_APSCHEDULER = True
except ImportError:  # pragma: no cover - environment dependent
    HAS_APSCHEDULER = False
try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None


def load_module():
    spec = importlib.util.spec_from_file_location('daily_schedule_under_test', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_repository_stub():
    class TaskConflict(RuntimeError):
        pass

    repository = types.ModuleType('QUANTAXIS.QASU.collection_repository')
    repository.TaskConflict = TaskConflict
    env_spec = importlib.util.spec_from_file_location(
        'QUANTAXIS.QAUtil.runtime_env', RUNTIME_ENV_PATH)
    runtime_env = importlib.util.module_from_spec(env_spec)
    env_spec.loader.exec_module(runtime_env)
    saved = {name: sys.modules.get(name) for name in STUBBED}
    sys.modules.update({
        'QUANTAXIS': types.ModuleType('QUANTAXIS'),
        'QUANTAXIS.QASU': types.ModuleType('QUANTAXIS.QASU'),
        'QUANTAXIS.QASU.collection_repository': repository,
        'QUANTAXIS.QAUtil': types.ModuleType('QUANTAXIS.QAUtil'),
        'QUANTAXIS.QAUtil.runtime_env': runtime_env,
    })
    return TaskConflict, saved


def restore_modules(saved):
    for name, value in saved.items():
        if value is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = value


class FakeScheduler:
    def __init__(self, existing=()):
        self.calls = []
        self.existing = set(existing)
        self.removed = []

    def add_job(self, function, trigger, **options):
        self.calls.append((function, trigger, options))
        return options['id']

    def get_job(self, job_id):
        return object() if job_id in self.existing else None

    def remove_job(self, job_id):
        self.removed.append(job_id)


class FakeRepository:
    def __init__(self, securities=SECURITIES):
        self.securities = list(securities)

    def security_ids(self):
        return list(self.securities)


class FakeManager:
    def __init__(self, task=None, error=None, securities=SECURITIES):
        self.task = task or {'task_id': 'a' * 32}
        self.error = error
        self.repository = FakeRepository(securities)
        self.payloads = []

    def submit(self, payload):
        self.payloads.append(payload)
        if self.error:
            raise self.error
        return self.task


class FakeBarManager:
    def __init__(self, task=None, error=None):
        self.task = task or {'task_id': 'b' * 32}
        self.error = error
        self.payloads = []

    def submit(self, payload):
        self.payloads.append(payload)
        if self.error:
            raise self.error
        return self.task


class FakeFunnelDB:
    def __init__(self, existing=None):
        self.existing = existing
        self.trading_calendar_days = self
        self.funnel_scan_runs = self

    def find(self, *args, **kwargs):
        return iter(())

    def find_one(self, *args, **kwargs):
        return self.existing


class FakeFunnelScanManager:
    def __init__(self, as_of, target, existing=None, error=None):
        self.inputs = types.SimpleNamespace(
            defaults=lambda: {'as_of_date': as_of, 'target_date': target})
        self.repository = types.SimpleNamespace(db=FakeFunnelDB(existing))
        self.error = error
        self.payloads = []

    def submit(self, payload):
        self.payloads.append(payload)
        if self.error:
            raise self.error
        return {'run_id': 'c' * 32}


class DailyScheduleTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()
        self.TaskConflict, saved = install_repository_stub()
        self.addCleanup(restore_modules, saved)
        self.addCleanup(setattr, self.module, '_MANAGER', None)
        self.addCleanup(setattr, self.module, '_FUNNEL_BAR_MANAGER', None)
        self.addCleanup(setattr, self.module, '_FUNNEL_SCAN_MANAGER', None)
        self.addCleanup(setattr, self.module, '_PAPER_SERVICE', None)
        self.addCleanup(setattr, self.module, '_INTRADAY_POOL', None)
        self.module._tdx_security_ids = lambda: list(SECURITIES)

    def test_window_is_bounded_lookback(self):
        self.assertEqual(
            self.module.build_payload(date(2026, 11, 2), SECURITIES, 10),
            {'start_date': '2026-10-23', 'end_date': '2026-11-02', 'mode': 'incremental',
             'period': 'day', 'securities': ['SH:600000', 'SZ:000001']})

    def test_zero_lookback_is_current_day_only(self):
        self.assertEqual(
            self.module.build_payload(date(2026, 11, 4), SECURITIES, 0),
            {'start_date': '2026-11-04', 'end_date': '2026-11-04',
             'mode': 'incremental', 'period': 'day',
             'securities': ['SH:600000', 'SZ:000001']})

    def test_rejects_datetime_and_bad_lookback(self):
        for value in (datetime(2026, 11, 2, 15), '2026-11-02', None):
            with self.assertRaises(ValueError):
                self.module.build_payload(value, SECURITIES)
        for value in (-1, 3661, 1.5, '10'):
            with self.assertRaises(ValueError):
                self.module.build_payload(date(2026, 11, 2), SECURITIES, value)

    def test_rejects_bad_security_lists(self):
        for value in ('SH:600000', [], ['SH:600000'] * 10001, ['SH:600000', 'SH:600000']):
            with self.assertRaises(ValueError):
                self.module.build_payload(date(2026, 11, 2), value)

    def test_submit_without_manager_is_unavailable(self):
        result = self.module.submit_daily_collection(today=date(2026, 11, 2))
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('not attached', result['reason'])

    def test_submit_without_known_securities_is_unavailable(self):
        self.module._tdx_security_ids = lambda: []
        manager = FakeManager(securities=[])
        self.module.attach_manager(manager)
        result = self.module.submit_daily_collection(today=date(2026, 11, 2))
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('0 verified TDX securities', result['reason'])
        self.assertEqual(manager.payloads, [])

    def test_submit_queues_bounded_payload(self):
        manager = FakeManager()
        self.module.attach_manager(manager)
        result = self.module.submit_daily_collection(today=date(2026, 11, 2))
        self.assertEqual(result, {'status': 'queued', 'task_id': 'a' * 32,
                                  'securities': 2, 'period': 'day'})
        self.assertEqual(manager.payloads, [self.module.build_payload(date(2026, 11, 2), SECURITIES, 120)])

    def test_hourly_and_weekly_submit_only_their_own_period(self):
        manager = FakeManager()
        self.module.attach_manager(manager)
        hourly = self.module.submit_hourly_collection(today=date(2026, 11, 2))
        weekly = self.module.submit_weekly_collection(today=date(2026, 11, 2))
        self.assertEqual(hourly['period'], '60min')
        self.assertEqual(weekly['period'], 'week')
        self.assertEqual([item['period'] for item in manager.payloads], ['60min', 'week'])
        self.assertTrue(all(item['mode'] == 'incremental' for item in manager.payloads))

    def test_build_payload_rejects_unknown_period(self):
        with self.assertRaises(ValueError):
            self.module.build_payload(date(2026, 11, 2), SECURITIES, 10, '2min')

    def test_active_task_conflict_is_reported_as_skipped(self):
        self.module.attach_manager(FakeManager(error=self.TaskConflict('Another collection task is active')))
        result = self.module.submit_daily_collection(today=date(2026, 11, 2))
        self.assertEqual(result['status'], 'skipped')
        self.assertIn('active', result['reason'])

    def test_funnel_bar_job_queues_rolling_window(self):
        manager = FakeBarManager()
        self.module.attach_funnel_bar_manager(manager)
        result = self.module.submit_funnel_bars()
        self.assertEqual(result['status'], 'queued')
        self.assertEqual(result['securities'], 2)
        self.assertEqual(manager.payloads[0]['securities'], sorted(SECURITIES))
        self.assertLess(manager.payloads[0]['start_date'],
                        manager.payloads[0]['end_date'])

    def test_funnel_bar_job_without_manager_is_unavailable(self):
        result = self.module.submit_funnel_bars()
        self.assertEqual(result['status'], 'unavailable')

    def test_calendar_refresh_without_manager_is_unavailable(self):
        result = self.module.submit_trading_calendar_refresh()
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('not attached', result['reason'])

    def test_index_daily_without_manager_is_unavailable(self):
        result = self.module.submit_index_daily()
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('not attached', result['reason'])

    def test_funnel_bar_job_conflict_is_skipped(self):
        self.module.attach_funnel_bar_manager(
            FakeBarManager(error=self.TaskConflict('Another funnel task is active')))
        result = self.module.submit_funnel_bars()
        self.assertEqual(result['status'], 'skipped')

    def test_funnel_daily_scan_without_manager_is_unavailable(self):
        self.assertEqual(self.module.submit_daily_funnel_scan()['status'], 'unavailable')

    def test_funnel_daily_scan_queues_latest_closed_snapshot(self):
        closed = self.module.latest_closed_day(None)
        target = closed + timedelta(days=1)
        manager = FakeFunnelScanManager(closed.isoformat(), target.isoformat())
        self.module.attach_funnel_scan_manager(manager)
        result = self.module.submit_daily_funnel_scan()
        self.assertEqual(result['status'], 'queued')
        self.assertEqual(result['as_of_date'], closed.isoformat())
        self.assertEqual(manager.payloads[0]['target_date'], target.isoformat())
        self.assertEqual(manager.payloads[0]['budget_yuan'], '100000')

    def test_funnel_daily_scan_rejects_stale_snapshot(self):
        closed = self.module.latest_closed_day(None)
        stale = closed - timedelta(days=3)
        manager = FakeFunnelScanManager(stale.isoformat(), closed.isoformat())
        self.module.attach_funnel_scan_manager(manager)
        result = self.module.submit_daily_funnel_scan()
        self.assertEqual(result['status'], 'stale')
        self.assertEqual(result['latest_closed_day'], closed.isoformat())
        self.assertEqual(manager.payloads, [])

    def test_funnel_daily_scan_is_idempotent_for_the_same_asof(self):
        closed = self.module.latest_closed_day(None)
        manager = FakeFunnelScanManager(
            closed.isoformat(), (closed + timedelta(days=1)).isoformat(),
            existing={'_id': 1, 'run_id': 'd' * 32})
        self.module.attach_funnel_scan_manager(manager)
        result = self.module.submit_daily_funnel_scan()
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(manager.payloads, [])

    def test_funnel_daily_scan_conflict_is_skipped(self):
        closed = self.module.latest_closed_day(None)
        manager = FakeFunnelScanManager(
            closed.isoformat(), (closed + timedelta(days=1)).isoformat(),
            error=RuntimeError('another run is active'))
        self.module.attach_funnel_scan_manager(manager)
        self.assertEqual(self.module.submit_daily_funnel_scan()['status'], 'skipped')

    @unittest.skipUnless(mongomock is not None, 'mongomock not installed')
    def test_held_intraday_force_submits_15_30_60(self):
        db = mongomock.MongoClient()['quantaxis']
        db.trading_calendar_days.insert_many([
            {'environment': 'dev', 'market': 'SH', 'date': f'2026-09-{day:02d}'}
            for day in range(1, 29)])
        manager = FakeManager()
        manager.repository.db = db
        service = types.SimpleNamespace(
            held_securities=lambda: ['SH:600000'],
            monitor=lambda: {'checked': 0, 'filled': 0, 'closed': 0, 'blocked': 0})
        self.module._MANAGER = manager
        self.module._PAPER_SERVICE = service
        result = self.module.submit_held_intraday_bars(force=True)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['period'] for item in result['submitted']],
                         ['15min', '30min', '60min'])
        self.assertTrue(all(item['securities'] == ['SH:600000']
                            for item in manager.payloads))
        self.assertEqual(len(manager.payloads), 3)

    def test_intraday_pool_requires_manager_and_pool(self):
        self.module._MANAGER = None
        self.module._INTRADAY_POOL = None
        self.assertEqual(self.module.submit_intraday_pool_collection()['status'],
                         'unavailable')
        self.module._MANAGER = FakeManager()
        self.assertEqual(self.module.submit_intraday_pool_collection()['status'],
                         'unavailable')

    def test_intraday_pool_force_submits_5min_for_the_pool(self):
        class _Pool:
            def resolve(self):
                return {'securities': ['SH:600000', 'SZ:000001'],
                        'counts': {'selected': 2}, 'truncated': False, 'errors': []}

        manager = FakeManager()
        self.module._MANAGER = manager
        self.module._INTRADAY_POOL = _Pool()
        result = self.module.submit_intraday_pool_collection(force=True)
        self.assertEqual(result['status'], 'queued')
        payload = manager.payloads[0]
        self.assertEqual(payload['period'], '5min')
        self.assertEqual(payload['scope'], 'specified')
        self.assertEqual(payload['securities'], ['SH:600000', 'SZ:000001'])
        self.assertEqual(payload['start_date'], payload['end_date'])
        self.assertEqual(result['count'], 2)

    def test_intraday_pool_conflict_is_skipped(self):
        class _Pool:
            def resolve(self):
                return {'securities': ['SH:600000'], 'counts': {}, 'truncated': False,
                        'errors': []}

        manager = FakeManager(error=self.TaskConflict('another task is active'))
        self.module._MANAGER = manager
        self.module._INTRADAY_POOL = _Pool()
        self.assertEqual(self.module.submit_intraday_pool_collection(force=True)['status'],
                         'skipped')

    def test_intraday_pool_empty_pool_is_skipped(self):
        class _Pool:
            def resolve(self):
                return {'securities': [], 'counts': {'selected': 0}, 'truncated': False,
                        'errors': ['holdings: boom']}

        manager = FakeManager()
        self.module._MANAGER = manager
        self.module._INTRADAY_POOL = _Pool()
        result = self.module.submit_intraday_pool_collection(force=True)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(manager.payloads, [])

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify the persisted cron job')
    def test_register_intraday_pool_collection_cron(self):
        scheduler = FakeScheduler()
        manager = FakeManager()
        pool = types.SimpleNamespace(resolve=lambda: {'securities': []})
        job_id = self.module.register_intraday_pool_collection(scheduler, manager, pool)
        self.assertEqual(job_id, self.module.INTRADAY_POOL_JOB_ID)
        function, trigger, options = scheduler.calls[0]
        self.assertIs(function, self.module.submit_intraday_pool_collection)
        self.assertEqual(options['id'], self.module.INTRADAY_POOL_JOB_ID)
        self.assertEqual(options['max_instances'], 1)
        self.assertEqual(options['misfire_grace_time'], 120)
        fields = {field.name: field for field in trigger.fields}
        self.assertEqual(str(fields['minute'].expressions[0]), '*/5')
        self.assertEqual(options.get('args', ()), ())

    def test_funnel_backtest_without_manager_is_unavailable(self):
        self.assertEqual(self.module.submit_daily_funnel_backtest()['status'], 'unavailable')

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify the persisted cron job')
    def test_register_uses_persisted_weekday_cron(self):
        scheduler = FakeScheduler()
        manager = FakeManager()
        job_id = self.module.register_daily_collection(scheduler, manager)
        function, trigger, options = scheduler.calls[0]
        self.assertEqual(job_id, self.module.JOB_ID)
        self.assertIs(function, self.module.submit_daily_collection)
        self.assertEqual(options['id'], self.module.JOB_ID)
        self.assertTrue(options['replace_existing'])
        self.assertTrue(options['coalesce'])
        self.assertEqual(options['max_instances'], 1)
        self.assertEqual(options['misfire_grace_time'], 3600)
        self.assertEqual(options['args'], (120,))
        self.assertEqual(getattr(trigger.timezone, 'key', str(trigger.timezone)), 'Asia/Shanghai')

        monday = datetime(2026, 11, 2, 0, 0, tzinfo=trigger.timezone)
        first = trigger.get_next_fire_time(None, monday)
        self.assertEqual((first.weekday(), first.hour, first.minute), (0, 16, 10))
        saturday = datetime(2026, 11, 7, 0, 0, tzinfo=trigger.timezone)
        second = trigger.get_next_fire_time(None, saturday)
        self.assertEqual((second.weekday(), second.hour, second.minute), (0, 16, 10))
        self.assertEqual(second - saturday, timedelta(days=2, hours=16, minutes=10))

        expected = [(self.module.JOB_ID, 16, 10),
                    (self.module.HOURLY_JOB_ID, 15, 10),
                    (self.module.WEEKLY_JOB_ID, 15, 20),
                    (self.module.CALENDAR_JOB_ID, 8, 35),
                    (self.module.INDEX_JOB_ID, 16, 40),
                    (self.module.FUNNEL_BAR_JOB_ID, 16, 45),
                    (self.module.BOARD_JOB_ID, 16, 20),
                    (self.module.BENCHMARK_JOB_ID, 16, 25),
                    (self.module.FINANCIAL_JOB_ID, 16, 30),
                    (self.module.FUNNEL_SCAN_JOB_ID, 17, 0),
                    (self.module.FUNNEL_BACKTEST_JOB_ID, 19, 30),
                    (self.module.FUNNEL_PIT_JOB_ID, 17, 30),
                    (self.module.HELD_INTRADAY_JOB_ID, 9, 0),
                    (self.module.FUNNEL_POSITION_JOB_ID, 17, 45)]
        self.assertEqual([call[2]['id'] for call in scheduler.calls],
                         [item[0] for item in expected])
        hourly_call = next(call for call in scheduler.calls
                           if call[2]['id'] == self.module.HOURLY_JOB_ID)
        weekly_call = next(call for call in scheduler.calls
                           if call[2]['id'] == self.module.WEEKLY_JOB_ID)
        self.assertEqual(hourly_call[2]['args'], (60,))
        self.assertEqual(weekly_call[2]['args'], (30,))
        self.assertEqual(set(self.module.PERIOD_JOB_IDS), {'day', '60min', 'week'})
        self.assertNotIn('1min', self.module.PERIOD_JOB_IDS)
        self.assertNotIn('5min', self.module.PERIOD_JOB_IDS)
        self.assertNotIn('15min', self.module.PERIOD_JOB_IDS)
        self.assertNotIn('30min', self.module.PERIOD_JOB_IDS)
        for (job_name, hour, minute), (_, call_trigger, _) in zip(expected, scheduler.calls):
            fire = call_trigger.get_next_fire_time(None, monday)
            self.assertEqual((fire.weekday(), fire.hour, fire.minute),
                             (0, hour, minute))
        calendar_call = next(call for call in scheduler.calls
                             if call[2]['id'] == self.module.CALENDAR_JOB_ID)
        self.assertIs(calendar_call[0], self.module.submit_trading_calendar_refresh)

    def test_latest_closed_day_uses_weekend_fallback(self):
        moment = datetime(2026, 11, 8, 16, 0, tzinfo=self.module.SHANGHAI)
        self.assertEqual(self.module.latest_closed_day(None, moment), date(2026, 11, 6))

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify the persisted cron job')
    def test_hourly_vpa_scan_runs_after_canonical_qfq_rebuild(self):
        """16:45 才重建当日 canonical QFQ；60 分钟扫描必须排在它之后。"""
        scheduler = FakeScheduler()
        scanner = types.SimpleNamespace(run_if_due=lambda timeframe='day': {'status': 'skipped'})
        self.module.register_vpa_scan(scheduler, scanner)
        hourly = next(call for call in scheduler.calls
                      if call[2]['id'] == self.module.VPA_HOURLY_SCAN_JOB_ID)
        trigger = hourly[1]
        fields = {field.name: field for field in trigger.fields}
        first_hour = int(fields['hour'].expressions[0].first)
        self.assertGreaterEqual(first_hour, 17,
                                '60 分钟扫描不得早于 16:45 的 canonical QFQ 重建')

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify the persisted cron job')
    def test_register_vpa_scan_delegates_to_run_if_due(self):
        scheduler = FakeScheduler()
        calls = []

        def run_if_due(timeframe='day'):
            calls.append(timeframe)
            return {'status': 'skipped', 'reason': 'fixture'}

        scanner = types.SimpleNamespace(run_if_due=run_if_due)
        job_id = self.module.register_vpa_scan(scheduler, scanner)
        self.assertEqual(job_id, self.module.VPA_SCAN_JOB_ID)
        ids = {call[2]['id'] for call in scheduler.calls}
        self.assertEqual(ids, {self.module.VPA_SCAN_JOB_ID,
                               self.module.VPA_HOURLY_SCAN_JOB_ID})
        daily = next(call for call in scheduler.calls
                     if call[2]['id'] == self.module.VPA_SCAN_JOB_ID)
        hourly = next(call for call in scheduler.calls
                      if call[2]['id'] == self.module.VPA_HOURLY_SCAN_JOB_ID)
        self.assertIs(daily[0], self.module.submit_daily_vpa_scan)
        self.assertIs(hourly[0], self.module.submit_hourly_vpa_scan)
        self.assertEqual(daily[2]['max_instances'], 1)
        self.assertEqual(hourly[2]['max_instances'], 1)
        self.assertEqual(self.module.submit_daily_vpa_scan()['status'], 'skipped')
        self.assertEqual(self.module.submit_hourly_vpa_scan()['status'], 'skipped')
        self.assertEqual(calls, ['day', '60min'])

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify the persisted cron job')
    def test_register_trend_scores_delegates_to_run_if_due(self):
        scheduler = FakeScheduler()
        calls = []

        def run_if_due():
            calls.append(True)
            return {'status': 'skipped', 'reason': 'fixture'}

        service = types.SimpleNamespace(run_if_due=run_if_due)
        job_id = self.module.register_trend_scores(scheduler, service)
        self.assertEqual(job_id, self.module.TREND_SCORES_JOB_ID)
        self.assertIn(self.module.TREND_SCORES_JOB_ID, self.module.JOB_IDS)
        function, trigger, options = scheduler.calls[0]
        self.assertIs(function, self.module.submit_daily_trend_scores)
        self.assertEqual(options['id'], self.module.TREND_SCORES_JOB_ID)
        self.assertTrue(options['replace_existing'])
        self.assertTrue(options['coalesce'])
        self.assertEqual(options['max_instances'], 1)
        self.assertEqual(options['misfire_grace_time'], 3600)
        monday = datetime(2026, 11, 2, 0, 0, tzinfo=trigger.timezone)
        fire = trigger.get_next_fire_time(None, monday)
        self.assertEqual((fire.weekday(), fire.hour, fire.minute), (0, 18, 0))
        self.assertEqual(self.module.submit_daily_trend_scores()['status'], 'skipped')
        self.assertEqual(calls, [True])

    @unittest.skipUnless(HAS_APSCHEDULER, 'apscheduler is required to verify job removal')
    def test_unregister_removes_only_existing_job(self):
        present = FakeScheduler(existing={self.module.JOB_ID})
        self.assertTrue(self.module.unregister_daily_collection(present))
        self.assertEqual(present.removed, [self.module.JOB_ID])
        absent = FakeScheduler()
        self.assertFalse(self.module.unregister_daily_collection(absent))
        self.assertEqual(absent.removed, [])


if __name__ == '__main__':
    unittest.main()
