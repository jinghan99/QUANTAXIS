"""Persistence contract tests; mocks are not evidence of actual committed rows."""
from unittest.mock import MagicMock
import unittest

from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from tests.QAStrategy.funnel.support import STORAGE


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock(spec=Database)
        self.db.name = 'quantaxis'
        self.db.funnel_scan_runs = MagicMock(spec=Collection)
        self.db.funnel_scan_candidates = MagicMock(spec=Collection)
        self.repository = STORAGE.ScanRepository(self.db)

    def test_construction_is_not_ddl_and_initialization_is_explicit(self):
        self.db.funnel_scan_runs.create_index.assert_not_called()
        self.repository.initialize()
        self.assertEqual(self.db.funnel_scan_runs.create_index.call_count, 2)
        self.assertEqual(self.db.funnel_scan_candidates.create_index.call_count, 2)

    def test_conflict_does_not_overwrite_active_run(self):
        self.db.funnel_scan_runs.insert_one.side_effect = DuplicateKeyError('fixture duplicate')
        with self.assertRaises(STORAGE.ScanConflict):
            self.repository.create(dict(run_id='fixture', status='pending'))
        self.db.funnel_scan_runs.update_one.assert_not_called()

    def test_candidate_is_atomic_insert_and_terminal_releases_slot(self):
        self.repository.save_result('fixture', dict(status='completed', candidates=[{'security_id': 'SH:600000'}]))
        operations = self.db.funnel_scan_candidates.bulk_write.call_args.args[0]
        self.assertEqual(len(operations), 1)
        self.assertTrue(operations[0]._upsert)
        self.assertIn('$setOnInsert', operations[0]._doc)
        update = self.db.funnel_scan_runs.update_one.call_args.args[1]
        self.assertIn('$unset', update)
        self.assertEqual(update['$set']['status'], 'completed')

    def test_reads_are_bounded_by_query_timeout(self):
        self.repository.run('fixture')
        self.assertEqual(self.db.funnel_scan_runs.find_one.call_args.kwargs['max_time_ms'], 15000)

    def test_cancel_only_requests_change_on_nonterminal_dev_run(self):
        self.db.funnel_scan_runs.find_one.return_value = {'run_id': 'fixture', 'cancel_requested': True}
        result = self.repository.cancel('fixture')
        query, update = self.db.funnel_scan_runs.update_one.call_args.args
        self.assertEqual(query['_id'], 'fixture')
        self.assertEqual(query['environment'], 'dev')
        self.assertEqual(set(query['status']['$nin']),
                         {'completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled'})
        self.assertEqual(update['$set']['cancel_requested'], True)
        self.assertNotIn('status', update['$set'])
        self.assertTrue(result['cancel_requested'])

    def test_cancel_unknown_run_returns_none(self):
        self.db.funnel_scan_runs.find_one.return_value = None
        self.assertIsNone(self.repository.cancel('missing'))

    def test_heartbeat_only_refreshes_liveness_for_the_owner(self):
        self.repository.heartbeat('fixture', 'instance-1')
        query, update = self.db.funnel_scan_runs.update_one.call_args.args
        self.assertEqual(query['instance_id'], 'instance-1')
        self.assertEqual(query['environment'], 'dev')
        self.assertEqual(set(update['$set']), {'heartbeat_at'})

    def test_finalize_releases_the_slot_and_never_overwrites_terminal_runs(self):
        self.db.funnel_scan_runs.update_one.return_value.modified_count = 1
        self.assertTrue(self.repository.finalize(
            'fixture', status='cancelled', error_type='Cancelled', reason='fixture reason'))
        query, update = self.db.funnel_scan_runs.update_one.call_args.args
        self.assertEqual(query['_id'], 'fixture')
        self.assertIn('$nin', query['status'])
        self.assertIn('$unset', update)
        self.assertEqual(update['$set']['status'], 'cancelled')
        self.assertEqual(update['$set']['phase'], 'finished')
        self.assertEqual(update['$set']['error_type'], 'Cancelled')

    def test_expire_stale_marks_old_heartbeats_and_frees_active_key(self):
        self.db.funnel_scan_runs.update_many.return_value.modified_count = 2
        recovered = self.repository.expire_stale(
            60, reason='fixture stale', exclude_instance='instance-1')
        self.assertEqual(recovered, 2)
        criteria, update = self.db.funnel_scan_runs.update_many.call_args.args
        self.assertEqual(criteria['instance_id'], {'$ne': 'instance-1'})
        self.assertIn('$or', criteria)
        self.assertEqual(update['$set']['status'], 'failed')
        self.assertEqual(update['$set']['error_type'], 'StaleRun')
        self.assertIn('$unset', update)
