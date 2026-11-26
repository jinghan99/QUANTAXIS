"""Collection repair contracts with a fake repository (no market writes)."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from run._bootstrap import configure_backend

configure_backend('dev')

from pymongo.errors import ServerSelectionTimeoutError  # noqa: E402

from QUANTAXIS.QAFetch.tdx_daily import CollectionCancelled  # noqa: E402
from QUANTAXIS.QASU.collection_repository import CollectionRepository, TaskConflict  # noqa: E402
from QUANTAXIS.QASU.daily_collection import DailyCollectionManager  # noqa: E402


class FailedItems:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None, **kwargs):
        return [row for row in self.rows if row.get('task_id') == query.get('task_id')
                and row.get('status') == 'failed']


class FakeDB:
    name = 'quantaxis'

    def __init__(self, rows):
        self.market_data_task_items = FailedItems(rows)


class FakeRepository:
    def __init__(self, task, rows):
        self._task = task
        self.db = FakeDB(rows)

    def task(self, task_id):
        return self._task if self._task and self._task['task_id'] == task_id else None

    def item_statuses(self, task_id):
        return [row for row in self.db.market_data_task_items.rows
                if row.get('task_id') == task_id]

    def security_ids(self):
        return ['SH:600000', 'SZ:000001', 'SZ:000002', 'SZ:000003']


PARENT = {
    'task_id': 'a' * 32, 'status': 'partial',
    'parameters': {'start_date': '2026-11-04', 'end_date': '2026-11-04',
                   'mode': 'incremental', 'source_mode': 'tdx_protocol',
                   'securities': ['SH:600000', 'SZ:000001', 'SZ:000002']},
}


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        rows = [
            {'task_id': 'a' * 32, 'status': 'failed', 'security_id': 'SH:600000'},
            {'task_id': 'a' * 32, 'status': 'failed', 'security_id': 'SZ:000001'},
            {'task_id': 'a' * 32, 'status': 'completed', 'security_id': 'SZ:000002'},
        ]
        self.manager = DailyCollectionManager(FakeRepository(dict(PARENT), rows),
                                              Path(self.temp.name))
        self.addCleanup(self.manager.close)
        self.manager.submit = MagicMock(return_value={'task_id': 'b' * 32, 'status': 'queued'})

    def test_repair_uses_only_failed_securities_and_records_lineage(self):
        result = self.manager.repair('a' * 32)
        self.assertEqual(result['task_id'], 'b' * 32)
        args, kwargs = self.manager.submit.call_args
        self.assertEqual(sorted(args[0]['securities']), ['SH:600000', 'SZ:000001'])
        self.assertEqual(args[0]['start_date'], '2026-11-04')
        self.assertEqual(args[0]['mode'], 'full')  # repair overwrites the failed window
        self.assertEqual(args[0]['source_mode'], 'tdx_protocol')
        self.assertEqual(kwargs['repair_of'], 'a' * 32)

    def test_only_terminal_partial_or_failed_tasks_can_be_repaired(self):
        for status in ('completed', 'running', 'cancelled', 'unsupported'):
            with self.subTest(status=status):
                self.manager.repository._task = dict(PARENT, status=status)
                with self.assertRaises(TaskConflict):
                    self.manager.repair('a' * 32)

    def test_missing_or_without_failures_is_explicit(self):
        self.assertIsNone(self.manager.repair('c' * 32))
        self.manager.repository.db.market_data_task_items.rows = [
            {'task_id': 'a' * 32, 'status': 'completed', 'security_id': 'SH:600000'},
            {'task_id': 'a' * 32, 'status': 'completed', 'security_id': 'SZ:000001'},
            {'task_id': 'a' * 32, 'status': 'completed', 'security_id': 'SZ:000002'},
        ]
        with self.assertRaises(TaskConflict):
            self.manager.repair('a' * 32)

    def test_full_market_repair_uses_evidence_universe_minus_completed(self):
        parent = dict(PARENT, task_id='d' * 32,
                      parameters={**PARENT['parameters'], 'securities': None})
        rows = [
            {'task_id': 'd' * 32, 'status': 'completed', 'security_id': 'SH:600000'},
            {'task_id': 'd' * 32, 'status': 'failed', 'security_id': 'SZ:000001'},
            {'task_id': 'd' * 32, 'status': 'running', 'security_id': 'SZ:000002'},
        ]
        manager = DailyCollectionManager(FakeRepository(parent, rows), Path(self.temp.name))
        self.addCleanup(manager.close)
        manager.submit = MagicMock(return_value={'task_id': 'e' * 32, 'status': 'queued'})
        folder = Path(self.temp.name) / ('d' * 32)
        folder.mkdir()
        universe = {'response': {'securities': [
            {'security_id': 'SH:600000'}, {'security_id': 'SZ:000001'},
            {'security_id': 'SZ:000002'}, {'security_id': 'SZ:000003'},
        ]}}
        with gzip.open(folder / '000001-universe.json.gz', 'wt', encoding='utf-8') as stream:
            json.dump(universe, stream)
        result = manager.repair('d' * 32)
        self.assertEqual(result['task_id'], 'e' * 32)
        args, kwargs = manager.submit.call_args
        self.assertEqual(args[0]['securities'], ['SZ:000001', 'SZ:000002', 'SZ:000003'])
        self.assertEqual(kwargs['repair_of'], 'd' * 32)

    def test_transient_cancel_check_does_not_abort_collection(self):
        class Source:
            def __init__(self, error):
                self.error = error

            def check_cancelled(self):
                raise self.error

        DailyCollectionManager._safe_check_cancelled(Source(ServerSelectionTimeoutError('timeout')))
        with self.assertRaises(CollectionCancelled):
            DailyCollectionManager._safe_check_cancelled(Source(CollectionCancelled()))

    def test_interrupted_repair_chain_can_continue_but_is_bounded(self):
        self.manager.repository._task['repair_depth'] = 1
        result = self.manager.repair('a' * 32)
        self.assertEqual(result['task_id'], 'b' * 32)
        self.assertEqual(self.manager.submit.call_args.kwargs['repair_depth'], 2)
        self.manager.submit.reset_mock()
        self.manager.repository._task['repair_depth'] = 3
        with self.assertRaises(TaskConflict):
            self.manager.repair('a' * 32)
        self.manager.submit.assert_not_called()


class RepositoryRetryTests(unittest.TestCase):
    def test_transient_mongo_error_is_replayed(self):
        repository = CollectionRepository(MagicMock(), retry_delays=(0, 0))
        attempts = {'count': 0}

        def operation():
            attempts['count'] += 1
            if attempts['count'] < 3:
                raise ServerSelectionTimeoutError('temporary')
            return 'ok'

        self.assertEqual(repository._retry(operation), 'ok')
        self.assertEqual(attempts['count'], 3)


if __name__ == '__main__':
    unittest.main()
