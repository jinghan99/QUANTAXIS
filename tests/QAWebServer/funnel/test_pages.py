"""List/detail/log HTTP contracts for the migrated funnel pages."""
from copy import deepcopy
import json
from pathlib import Path
from threading import Lock
import unittest

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

from tests.QAStrategy.funnel.support import TASKS, ROOT, WEB
FunnelTaskManager = TASKS.FunnelTaskManager
funnel_routes = WEB.funnel_routes

RUN_ID = 'a' * 32
REQUEST = dict(as_of_date='2026-10-30', target_date='2026-11-02', budget_yuan='100000.00')


class ReadyInputs:
    def defaults(self):
        return {'as_of_date': '2026-10-30', 'target_date': '2026-11-02', 'date_semantics': 'fixture'}

    def preflight(self, as_of_date):
        if as_of_date != '2026-10-30':
            raise ValueError('fixture invalid date')
        return {'status': 'ready', 'ready': True, 'as_of_date': as_of_date,
                'components': [{'component': 'funnel_bar_snapshot', 'status': 'stored'}],
                'blocking_reasons': [], 'parameter_version': 'fixture_v1'}

    def load(self, *args):
        raise AssertionError('page contract tests must not scan')


class ViewRepository:
    def __init__(self):
        self.lock = Lock()
        self.rows = {RUN_ID: {
            'run_id': RUN_ID, '_id': RUN_ID, 'environment': 'dev', 'status': 'partial', 'phase': 'finished',
            'parameters': {'as_of_date': '2026-10-30', 'target_date': '2026-11-02', 'budget_yuan': '100000'},
            'created_at': '2026-10-30T08:00:00+00:00', 'finished_at': '2026-10-30T08:00:10+00:00',
            'processed': 3, 'total': 3, 'parameter_version': 'fixture_v1',
            'result': {'universe_version': 'fixture', 'decision_time': '2026-10-30T16:00:00+08:00'},
        }}
        self.candidates = [
            {'run_id': RUN_ID, 'environment': 'dev', 'security_id': 'SH:600000', 'name': '浦发银行',
             'sector': '银行', 'signal': 'buy', 'status': 'evaluated', 'capacity_pass': True,
             'scores': {'total': 80.0, 'final_rank': 90.0, 'probability': 70.0, 'potential': 60.0},
             'details': {'raw_close': 10.0, 'pct_change': 1.2}},
            {'run_id': RUN_ID, 'environment': 'dev', 'security_id': 'SZ:300390', 'name': '天华新能',
             'sector': '电气机械', 'signal': 'watch', 'status': 'evaluated', 'capacity_pass': True,
             'scores': {'total': 54.0, 'final_rank': 70.0, 'probability': 60.0, 'potential': 72.0},
             'details': {'raw_close': 20.0, 'pct_change': -0.5}},
            {'run_id': RUN_ID, 'environment': 'dev', 'security_id': 'BJ:920000', 'name': '安徽凤凰',
             'sector': '汽车制造', 'signal': 'skip', 'status': 'unavailable', 'capacity_pass': False,
             'scores': {}, 'details': {}},
        ]
        self.log_rows = []

    def create(self, task):
        self.rows[task['run_id']] = deepcopy(task)

    def update(self, run_id, terminal=False, **fields):
        self.rows[run_id].update(deepcopy(fields))

    def run(self, run_id):
        row = deepcopy(self.rows.get(run_id))
        if row:
            row.pop('_id', None)
        return row

    def runs(self):
        return [dict(self.run(run_id), signal_counts={'buy': 1, 'watch': 1, 'skip': 1})
                for run_id in self.rows]

    def cancel(self, run_id):
        return self.run(run_id)

    def candidates(self, run_id, offset, limit):
        return self.candidates[offset:offset + limit]

    def candidate_page(self, run_id, offset, limit, signal, query, sector, sort):
        def matches(row):
            if signal == 'unavailable':
                return row['status'] == 'unavailable'
            if signal == 'skip':
                return row['signal'] == 'skip' and row['status'] != 'unavailable'
            if signal == 'all':
                return True
            return row['signal'] == signal
        rows = [row for row in self.candidates
                if matches(row)
                and (not sector or row['sector'] == sector)
                and (not query or query.lower() in (row['name'] + row['security_id']).lower())]
        return {'total': len(rows), 'items': rows[offset:offset + limit], 'summary': self.summary(run_id)}

    def candidate(self, run_id, security_id):
        return next((row for row in self.candidates if row['security_id'] == security_id), None)

    def summary(self, run_id):
        return {'total': 3, 'signals': {'buy': 1, 'watch': 1, 'skip': 1},
                'statuses': {'evaluated': 2, 'unavailable': 1}, 'evaluated': 2,
                'unavailable': 1, 'average_total_score': 67.0,
                'sectors': [{'name': '银行', 'count': 1}]}

    def append_log(self, run_id, level, message, **fields):
        row = dict(fields, run_id=run_id, level=level, message=message,
                   sequence=len(self.log_rows) + 1, created_at='2026-10-30T08:00:00+00:00')
        self.log_rows.append(row)
        return row

    def logs(self, run_id, after=0, limit=500):
        return [row for row in self.log_rows if row['sequence'] > after][:limit]

    def log_latest(self, run_id):
        return self.log_rows[-1]['sequence'] if self.log_rows else None


class PageTests(AsyncHTTPTestCase):
    def get_app(self):
        self.repository = ViewRepository()
        self.repository.append_log(RUN_ID, 'info', '扫描已排队', phase='pending')
        self.repository.append_log(RUN_ID, 'info', '开始评分', phase='scoring')
        self.manager = FunnelTaskManager(self.repository, ReadyInputs())
        return Application(funnel_routes(self.manager))

    def tearDown(self):
        self.manager.close()
        super().tearDown()

    def test_candidate_filtering_detail_and_summary(self):
        data = json.loads(self.fetch(
            '/strategies/funnel/api/runs/' + RUN_ID + '/candidates?signal=watch&q=天华&sort=score').body)
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['items'][0]['security_id'], 'SZ:300390')
        self.assertEqual(data['summary']['signals']['buy'], 1)

        detail = json.loads(self.fetch(
            '/strategies/funnel/api/runs/' + RUN_ID + '/candidate?security_id=SZ:300390').body)
        self.assertEqual(detail['item']['name'], '天华新能')

        summary = json.loads(self.fetch('/strategies/funnel/api/runs/' + RUN_ID + '/summary').body)
        self.assertEqual(summary['unavailable'], 1)

    def test_logs_incremental_cursor(self):
        first = json.loads(self.fetch('/strategies/funnel/api/runs/' + RUN_ID + '/logs?after=0').body)
        self.assertEqual([row['sequence'] for row in first['items']], [1, 2])
        self.assertTrue(first['available'])
        self.assertEqual(first['latest'], 2)
        second = json.loads(self.fetch('/strategies/funnel/api/runs/' + RUN_ID + '/logs?after=1').body)
        self.assertEqual([row['sequence'] for row in second['items']], [2])
        self.assertEqual(second['next'], 2)

    def test_invalid_filters_and_unknown_runs(self):
        for query in ('signal=nope', 'sort=nope', 'limit=201', 'q=' + 'x' * 65):
            with self.subTest(query=query):
                self.assertEqual(self.fetch(
                    '/strategies/funnel/api/runs/' + RUN_ID + '/candidates?' + query).code, 400)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/runs/' + RUN_ID + '/candidate?security_id=600000').code, 400)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/runs/' + 'b' * 32 + '/summary').code, 404)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/runs/' + 'b' * 32 + '/logs?after=0').code, 404)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/runs/' + 'b' * 32 + '/candidates?signal=buy').code, 404)


if __name__ == '__main__':
    unittest.main()
