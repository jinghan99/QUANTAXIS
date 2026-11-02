"""HTTP/task contracts with an explicit in-memory fixture, not persistence evidence."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Lock
import unittest

from tests.QAStrategy.funnel.support import TASKS, STORAGE, WEB, ROOT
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

    def candidates(self, run_id, offset, limit):
        return []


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
            self.assertEqual(repository.cancel(task['run_id'])['status'], 'unavailable')
            self.assertNotEqual(manager.submit(REQUEST)['run_id'], task['run_id'])
        finally:
            manager.close()


class HTTPTests(AsyncHTTPTestCase):
    def get_app(self):
        self.manager = FunnelTaskManager(MemoryRepository(), UnavailableInputs())
        page = ROOT / 'QUANTAXIS/QAWebServer/funnel/web/index.html'
        return Application(funnel_routes(self.manager, page))

    def tearDown(self):
        self.manager.close()
        super().tearDown()

    def test_page_and_preflight_expose_real_error_state(self):
        response = self.fetch('/strategies/funnel')
        self.assertEqual(response.code, 200)
        self.assertIn('开始漏斗扫描', response.body.decode('utf-8'))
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


@unittest.skipUnless(shutil.which('node'), 'Node unavailable; page outcome function not verified')
class PageOutcomeTests(unittest.TestCase):
    def evaluate(self, cases):
        page = (ROOT / 'QUANTAXIS/QAWebServer/funnel/web/index.html').read_text(encoding='utf-8')
        function = page[page.index('function resultPresentation('):page.index('async function selectRun(')]
        script = function + '\nconsole.log(JSON.stringify(' + json.dumps(cases) + '.map(x=>resultPresentation(x.state,x.items))));'
        result = subprocess.run([shutil.which('node'), '-'], input=script, capture_output=True,
                                text=True, encoding='utf-8', timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_failed_cancelled_unsupported_and_unknown_do_not_claim_zero_candidates(self):
        states = ('failed', 'cancelled', 'unavailable', 'unsupported', 'unexpected')
        cases = [dict(state=state, items=items) for state in states
                 for items in ([], [{'signal': 'buy', 'capacity_pass': True}])]
        for result in self.evaluate(cases):
            self.assertFalse(result['complete'])
            self.assertEqual(result['count'], '-')
            self.assertNotEqual(result['kind'], 'success')
            self.assertNotEqual(result['empty'], '本次没有通过筛选的证券')

    def test_completed_and_partial_keep_real_zero_and_capacity_filtering(self):
        items = [dict(signal='buy', capacity_pass=True), dict(signal='watch', capacity_pass=False),
                 dict(signal='skip', capacity_pass=True)]
        results = self.evaluate([dict(state='completed', items=[]), dict(state='completed', items=items),
                                 dict(state='partial', items=[])])
        self.assertEqual([result['count'] for result in results], ['0', '1', '0'])
        self.assertTrue(all(result['complete'] for result in results))
        self.assertEqual(results[0]['kind'], 'success')
        self.assertEqual(results[2]['kind'], 'blocked')
        self.assertIn('部分', results[2]['empty'])


if __name__ == '__main__':
    unittest.main()
