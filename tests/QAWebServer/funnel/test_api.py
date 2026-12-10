"""HTTP/task contracts with an explicit in-memory fixture, not persistence evidence."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import sys
from threading import Lock
import unittest

from tests.QAStrategy.funnel.support import BACKTEST, TASKS, STORAGE, WEB
FunnelTaskManager = TASKS.FunnelTaskManager
ScanConflict = STORAGE.ScanConflict
TERMINAL = TASKS.TERMINAL
validate_request = TASKS.validate_request
funnel_routes = WEB.funnel_routes
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

REQUEST = dict(as_of_date='2026-10-30', target_date='2026-11-02', budget_yuan='100000.00')


class MemoryRepository:
    def __init__(self):
        self.rows = {}
        self.lock = Lock()
        self.log_rows = []

    def create(self, task):
        with self.lock:
            if any(t['status'] not in TERMINAL for t in self.rows.values()):
                raise ScanConflict('fixture conflict')
            self.rows[task['run_id']] = deepcopy(task)

    def update(self, run_id, terminal=False, **fields):
        with self.lock:
            self.rows[run_id].update(deepcopy(fields))

    def run(self, run_id):
        with self.lock:
            result = deepcopy(self.rows.get(run_id))
        if result:
            result.pop('_id', None)
        return result

    def runs(self):
        return [self.run(run_id) for run_id in tuple(self.rows)]

    def cancel(self, run_id):
        if run_id not in self.rows:
            return None
        with self.lock:
            if self.rows[run_id]['status'] not in TERMINAL:
                self.rows[run_id]['cancel_requested'] = True
        return self.run(run_id)

    def heartbeat(self, run_id, instance_id):
        with self.lock:
            row = self.rows.get(run_id)
            if row and row.get('instance_id') == instance_id and row['status'] not in TERMINAL:
                row['heartbeat_at'] = 'fixture-heartbeat'

    def finalize(self, run_id, *, status, error_type, reason, result=None):
        with self.lock:
            row = self.rows.get(run_id)
            if not row or row['status'] in TERMINAL:
                return False
            row.update(status=status, phase='failed' if status == 'failed' else 'finished',
                       error_type=error_type, error=reason, stale_reason=reason,
                       finished_at='fixture-finished', updated_at='fixture-finished')
            row.pop('active_key', None)
            return True

    def expire_stale(self, max_age_seconds, *, reason, exclude_instance=None):
        recovered = 0
        with self.lock:
            for row in self.rows.values():
                if row['status'] in TERMINAL:
                    continue
                if exclude_instance and row.get('instance_id') == exclude_instance:
                    continue
                row.update(status='failed', phase='failed', error_type='StaleRun',
                           error=reason, stale_reason=reason,
                           finished_at='fixture-finished', updated_at='fixture-finished')
                row.pop('active_key', None)
                recovered += 1
        return recovered

    def candidates(self, run_id, offset, limit):
        return []

    def append_log(self, run_id, level, message, **fields):
        row = dict(fields, run_id=run_id, level=level, message=message,
                   sequence=len(self.log_rows) + 1)
        self.log_rows.append(row)
        return row

    def logs(self, run_id, after=0, limit=500):
        return [row for row in self.log_rows if row['sequence'] > after][:limit]

    def log_latest(self, run_id):
        return self.log_rows[-1]['sequence'] if self.log_rows else None


class UnavailableInputs:
    def defaults(self):
        return {'as_of_date': '2026-10-30', 'target_date': '2026-11-02'}

    def preflight(self, as_of_date):
        if as_of_date != '2026-10-30':
            raise ValueError('fixture invalid date')
        return dict(status='unavailable', ready=False, as_of_date=as_of_date,
                    components=[], blocking_reasons=['fixture: no PIT factors'],
                    raw_securities_observed=None, raw_with_at_least_200_bars=None,
                    qfq_snapshot_groups_observed=None, qfq_groups_with_at_least_200_bars=None)

    def load(self, *args):
        raise AssertionError('unavailable preflight must not invoke scan inputs')


class TaskContractTests(unittest.TestCase):
    def test_request_validation(self):
        self.assertEqual(validate_request(REQUEST), REQUEST)
        for changes in ({'budget_yuan': 100000}, {'budget_yuan': 'NaN'}, {'budget_yuan': '-1'},
                        {'target_date': '2026-10-30'}, {'as_of_date': '2026-1-01'},
                        {'as_of_date': '2099-01-01', 'target_date': '2099-01-02'}, {'other': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request(dict(REQUEST, **changes))

    def test_blocked_run_persists_failure_semantics_and_releases_active_slot(self):
        repository = MemoryRepository()
        manager = FunnelTaskManager(repository, UnavailableInputs())
        try:
            task = manager.submit(REQUEST)
            # Submitting a sentinel to the single worker waits for the real task.
            manager.worker.submit(lambda: None).result(timeout=5)
            result = repository.run(task['run_id'])
            self.assertEqual(result['status'], 'unavailable')
            self.assertFalse(result['result']['business_success'])
            self.assertEqual(result['result']['candidate_count'], 0)
            self.assertIn('fixture: no PIT factors', result['blocking_reasons'])
            self.assertTrue(repository.log_rows)
            self.assertEqual(repository.log_rows[0]['message'], '扫描已排队；参数 as_of=2026-10-30 target=2026-11-02 budget=100000.00')
            self.assertIn('预检未通过', repository.log_rows[-1]['message'])
            self.assertEqual(repository.cancel(task['run_id'])['status'], 'unavailable')
            self.assertNotEqual(manager.submit(REQUEST)['run_id'], task['run_id'])
        finally:
            manager.close()

    def test_cancel_without_local_worker_finalizes_immediately(self):
        repository = MemoryRepository()
        repository.rows['orphan'] = {
            'run_id': 'orphan', '_id': 'orphan', 'environment': 'dev', 'status': 'running',
            'processed': 225, 'total': 5051, 'active_key': 'dev:funnel',
        }
        manager = FunnelTaskManager(repository, UnavailableInputs())
        try:
            result = manager.cancel('orphan')
            self.assertEqual(result['status'], 'cancelled')
            self.assertEqual(result['error_type'], 'Cancelled')
            self.assertNotIn('active_key', result)
        finally:
            manager.close()

    def test_watchdog_does_not_exclude_its_own_stale_run(self):
        repository = MemoryRepository()
        calls = []

        def expire_stale(max_age_seconds, *, reason, exclude_instance=None,
                         exclude_run=None):
            calls.append((exclude_instance, exclude_run))
            return 0

        repository.expire_stale = expire_stale
        manager = FunnelTaskManager(repository, UnavailableInputs())
        try:
            manager._watchdog_tick()
            # 没有活动运行时，本实例的陈旧运行仍会被回收（不排除实例）。
            self.assertEqual(calls, [(None, None)])
            # 活动运行刚被心跳：同一次 tick 内不得判死，只排除这一个运行。
            manager._heartbeat_active = lambda: 'live-run'
            manager._watchdog_tick()
            self.assertEqual(calls[-1], (None, 'live-run'))
        finally:
            manager.close()

    def test_cancel_of_a_live_remote_run_only_requests_change(self):
        repository = MemoryRepository()
        repository.rows['remote'] = {
            'run_id': 'remote', '_id': 'remote', 'environment': 'dev', 'status': 'running',
            'instance_id': 'another-backend', 'heartbeat_at': datetime.now(timezone.utc).isoformat(),
        }
        manager = FunnelTaskManager(repository, UnavailableInputs())
        try:
            result = manager.cancel('remote')
            self.assertEqual(result['status'], 'running')
            self.assertTrue(result['cancel_requested'])
        finally:
            manager.close()

    def test_recovery_fails_runs_left_by_a_previous_process(self):
        repository = MemoryRepository()
        repository.rows['orphan'] = {
            'run_id': 'orphan', '_id': 'orphan', 'environment': 'dev', 'status': 'running',
            'instance_id': 'previous-process', 'active_key': 'dev:funnel',
        }
        manager = FunnelTaskManager(repository, UnavailableInputs())
        try:
            self.assertEqual(manager.recover_orphans(), 1)
            recovered = repository.run('orphan')
            self.assertEqual(recovered['status'], 'failed')
            self.assertEqual(recovered['error_type'], 'StaleRun')
            self.assertNotIn('active_key', recovered)
        finally:
            manager.close()


class FakeBacktestRepository:
    def trades(self, **filters):
        return [{'signal': 'buy', 'horizon': 1, 'status': 'matured',
                 'return_net': 0.02, 'excess_return': 0.01}]


class FakePitAuditor:
    def audit_run(self, run_id):
        return {'run_id': run_id, 'as_of_date': '2026-11-06', 'ready': True,
                'status': 'ready', 'blocking_reasons': [], 'components': []}

    def audit(self, as_of):
        return {'run_id': None, 'as_of_date': as_of, 'ready': True,
                'status': 'ready', 'blocking_reasons': [], 'components': []}


class FakePitRepository:
    def upsert(self, audit):
        return audit


class FakePaperAccounts:
    def list(self, model):
        return {'items': [{'account_cookie': 'funnel_paper', 'balance': 100000,
                           'available': 99000, 'positions': 0}]}


class FakePaperService:
    def list_tasks(self, run_id=None):
        return [{'task_id': 'pt_' + 'a' * 32, 'run_id': run_id or 'r' * 32,
                 'security_id': 'SH:600018', 'status': 'pending_entry', 'quantity': 100}]

    def create_task(self, run_id, security_id, *, account_cookie='funnel_paper', quantity=None):
        return {'task_id': 'pt_' + 'b' * 32, 'run_id': run_id,
                'security_id': security_id, 'status': 'pending_entry',
                'quantity': quantity or 100}

    def cancel(self, task_id):
        return {'task_id': task_id, 'status': 'cancelled'}


class HTTPTests(AsyncHTTPTestCase):
    def get_app(self):
        self.manager = FunnelTaskManager(MemoryRepository(), UnavailableInputs())
        self.manager.backtest_repository = FakeBacktestRepository()
        self.manager.backtest_summarize = BACKTEST.summarize
        self.manager.pit_auditor = FakePitAuditor()
        self.manager.pit_repository = FakePitRepository()
        self.manager.accounts = FakePaperAccounts()
        self.manager.paper_positions = FakePaperService()
        return Application(funnel_routes(self.manager))

    def tearDown(self):
        self.manager.close()
        super().tearDown()

    def test_page_removed_and_preflight_exposes_real_error_state(self):
        self.assertEqual(self.fetch('/strategies/funnel').code, 404)
        response = self.fetch('/strategies/funnel/api/preflight?as_of_date=2026-10-30')
        data = json.loads(response.body)
        self.assertEqual(data['status'], 'unavailable')
        self.assertFalse(data['ready'])
        self.assertEqual(self.fetch('/strategies/funnel/api/preflight?as_of_date=invalid').code, 400)

    def test_submit_is_accepted_not_business_success(self):
        response = self.fetch('/strategies/funnel/api/runs', method='POST', body=json.dumps(REQUEST))
        self.assertEqual(response.code, 202)
        data = json.loads(response.body)
        self.assertEqual(data['status'], 'pending')
        self.assertFalse(data['production_eligible'])
        self.manager.worker.submit(lambda: None).result(timeout=5)
        read = self.fetch('/strategies/funnel/api/runs/' + data['run_id'])
        self.assertEqual(json.loads(read.body)['status'], 'unavailable')

    def test_backtest_summary_is_exposed_per_run_and_globally(self):
        run_id = 'a' * 32
        run_data = json.loads(self.fetch(
            '/strategies/funnel/api/runs/' + run_id + '/backtest').body)
        self.assertEqual(run_data['run_id'], run_id)
        self.assertEqual(run_data['groups'][0]['n'], 1)
        self.assertEqual(run_data['groups'][0]['win_rate'], 1.0)
        global_data = json.loads(self.fetch('/strategies/funnel/api/backtest/summary').body)
        self.assertEqual(global_data['groups'][0]['win_rate'], 1.0)

    def test_paper_position_accounts_create_and_list(self):
        accounts = json.loads(self.fetch('/strategies/funnel/api/positions/accounts').body)
        self.assertEqual(accounts['items'][0]['account_cookie'], 'funnel_paper')
        created = json.loads(self.fetch(
            '/strategies/funnel/api/positions', method='POST',
            body=json.dumps({'run_id': 'r' * 32, 'security_id': 'SH:600018'})).body)
        self.assertEqual(created['status'], 'pending_entry')
        listed = json.loads(self.fetch(
            '/strategies/funnel/api/positions?run_id=' + 'r' * 32).body)
        self.assertEqual(listed['items'][0]['security_id'], 'SH:600018')
        cancelled = json.loads(self.fetch(
            '/strategies/funnel/api/positions/pt_' + 'b' * 32 + '/cancel',
            method='POST', body='{}').body)
        self.assertEqual(cancelled['status'], 'cancelled')

    def test_pit_audit_is_exposed_per_run_and_date(self):
        run_id = 'a' * 32
        run_data = json.loads(self.fetch(
            '/strategies/funnel/api/runs/' + run_id + '/pit').body)
        self.assertEqual(run_data['run_id'], run_id)
        self.assertTrue(run_data['ready'])
        date_data = json.loads(self.fetch(
            '/strategies/funnel/api/pit/audit?as_of_date=2026-11-06').body)
        self.assertTrue(date_data['ready'])
        self.assertEqual(date_data['as_of_date'], '2026-11-06')

    def test_unknown_coverage_is_json_null_not_zero(self):
        data = json.loads(self.fetch('/strategies/funnel/api/preflight?as_of_date=2026-10-30').body)
        for field in ('raw_securities_observed', 'raw_with_at_least_200_bars',
                      'qfq_snapshot_groups_observed', 'qfq_groups_with_at_least_200_bars'):
            self.assertIn(field, data)
            self.assertIsNone(data[field])
        self.assertFalse(data['ready'])

    def test_invalid_body_unknown_run_and_pagination(self):
        self.assertEqual(self.fetch('/strategies/funnel/api/runs', method='POST', body='{').code, 400)
        self.assertEqual(self.fetch('/strategies/funnel/api/runs/' + 'a' * 32).code, 404)
        self.assertEqual(self.fetch('/strategies/funnel/api/runs/' + 'a' * 32 + '/cancel').code, 405)
        self.assertEqual(self.fetch('/strategies/funnel/api/runs/' + 'a' * 32 + '/candidates?limit=201').code, 400)
