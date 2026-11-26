"""Repository list/detail/log contracts with an in-memory Mongo fixture."""
import unittest
from unittest.mock import patch

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from tests.QAStrategy.funnel.support import STORAGE


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class RepositoryViewTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = STORAGE.ScanRepository(self.db)
        self.db.funnel_scan_runs.insert_many([
            {'_id': 'a' * 32, 'run_id': 'a' * 32, 'environment': 'dev', 'status': 'partial',
             'parameters': {'target_date': '2026-11-04'}, 'created_at': '2026-11-04T06:30:00+00:00'},
            {'_id': 'b' * 32, 'run_id': 'b' * 32, 'environment': 'dev', 'status': 'completed',
             'parameters': {'target_date': '2026-11-03'}, 'created_at': '2026-11-03T06:30:00+00:00'},
        ])
        self.db.funnel_scan_candidates.insert_many([
            {'run_id': 'a' * 32, 'environment': 'dev', 'security_id': 'SH:600000', 'name': '浦发银行',
             'sector': '银行', 'signal': 'buy', 'status': 'evaluated', 'capacity_pass': True,
             'scores': {'total': 80.5, 'final_rank': 91.0, 'probability': 70.0, 'potential': 60.0}},
            {'run_id': 'a' * 32, 'environment': 'dev', 'security_id': 'SZ:300390', 'name': '天华新能',
             'sector': '电气机械', 'signal': 'watch', 'status': 'evaluated', 'capacity_pass': True,
             'scores': {'total': 54.4, 'final_rank': 77.0, 'probability': 63.0, 'potential': 70.0}},
            {'run_id': 'a' * 32, 'environment': 'dev', 'security_id': 'BJ:920000', 'name': '安徽凤凰',
             'sector': '汽车制造', 'signal': 'skip', 'status': 'evaluated', 'capacity_pass': False,
             'scores': {'total': 20.0, 'final_rank': 12.0, 'probability': 30.0, 'potential': 20.0}},
            {'run_id': 'a' * 32, 'environment': 'dev', 'security_id': 'SZ:000001', 'name': '平安银行',
             'sector': '银行', 'signal': 'skip', 'status': 'unavailable', 'capacity_pass': False,
             'scores': {}},
        ])

    def test_runs_attach_signal_counts_without_loading_candidates_payload(self):
        rows = self.repo.runs()
        self.assertEqual([row['run_id'] for row in rows], ['a' * 32, 'b' * 32])
        self.assertEqual(rows[0]['signal_counts'], {'buy': 1, 'watch': 1, 'skip': 2})
        self.assertEqual(rows[0]['status_counts'], {'evaluated': 3, 'unavailable': 1})
        self.assertEqual(rows[1]['signal_counts'], {})

    def test_candidate_page_filters_and_searches(self):
        page = self.repo.candidate_page('a' * 32, 0, 10, 'watch', '', '', 'rank')
        self.assertEqual(page['total'], 1)
        self.assertEqual(page['items'][0]['security_id'], 'SZ:300390')
        self.assertEqual(page['summary']['signals'], {'buy': 1, 'watch': 1, 'skip': 2})

        found = self.repo.candidate_page('a' * 32, 0, 10, 'all', '天华', '', 'score')
        self.assertEqual([row['security_id'] for row in found['items']], ['SZ:300390'])

        unavailable = self.repo.candidate_page('a' * 32, 0, 10, 'unavailable', '', '', 'rank')
        self.assertEqual([row['security_id'] for row in unavailable['items']], ['SZ:000001'])

        skip = self.repo.candidate_page('a' * 32, 0, 10, 'skip', '', '', 'rank')
        self.assertEqual([row['security_id'] for row in skip['items']], ['BJ:920000'])

    def test_candidate_lookup_and_summary(self):
        self.assertEqual(self.repo.candidate('a' * 32, 'SH:600000')['name'], '浦发银行')
        self.assertIsNone(self.repo.candidate('a' * 32, 'SH:600001'))
        summary = self.repo.summary('a' * 32)
        self.assertEqual(summary['total'], 4)
        self.assertEqual(summary['evaluated'], 3)
        self.assertEqual(summary['unavailable'], 1)
        self.assertEqual(summary['average_total_score'], 51.63)
        self.assertIn({'name': '银行', 'count': 2}, summary['sectors'])

    def test_logs_are_ordered_and_incremental(self):
        self.repo.append_log('a' * 32, 'info', 'first', phase='pending')
        second = self.repo.append_log('a' * 32, 'warning', 'second', phase='loading')
        self.assertEqual(second['sequence'], 2)
        self.assertEqual([row['message'] for row in self.repo.logs('a' * 32)],
                         ['first', 'second'])
        self.assertEqual([row['message'] for row in self.repo.logs('a' * 32, after=1)],
                         ['second'])
        self.assertEqual(self.repo.log_latest('a' * 32), 2)

    def test_save_result_persists_counts_for_list_page(self):
        result = {
            'status': 'partial',
            'candidates': [
                {'security_id': 'SH:600000', 'signal': 'buy', 'status': 'evaluated',
                 'scores': {'total': 80.0}},
                {'security_id': 'SZ:300390', 'signal': 'watch', 'status': 'evaluated',
                 'scores': {'total': 50.0}},
                {'security_id': 'BJ:920000', 'signal': 'skip', 'status': 'unavailable',
                 'scores': {}},
            ],
        }
        with patch.object(self.db.funnel_scan_candidates, 'bulk_write'):
            self.repo.save_result('a' * 32, result)
        run = self.repo.run('a' * 32)
        self.assertEqual(run['result']['signal_counts'], {'buy': 1, 'watch': 1, 'skip': 1})
        self.assertEqual(run['result']['scored_count'], 2)
        self.assertEqual(run['result']['unavailable_count'], 1)


if __name__ == '__main__':
    unittest.main()
