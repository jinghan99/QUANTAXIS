"""Bounded preflight contracts; storage fixtures do not establish market readiness."""
from types import SimpleNamespace
from unittest.mock import MagicMock
import unittest

from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import ExecutionTimeout
from run._funnel_packages import component
from tests.QAStrategy.funnel.support import PACKAGES

INPUTS = component(PACKAGES, 'QAFetch', 'inputs')
COVERAGE = ('raw_securities_observed', 'raw_with_at_least_200_bars',
            'qfq_snapshot_groups_observed', 'qfq_groups_with_at_least_200_bars')


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock(spec=Database)
        self.db.name = 'quantaxis'
        self.db.list_collection_names.return_value = [
            'stock_list', 'stock_day', 'stock_day_qfq', 'stock_xdxr', 'market_data_tasks']
        self.db.command.return_value = {'count': 123}
        for name in ('stock_day', 'stock_day_qfq', 'market_data_tasks'):
            setattr(self.db, name, MagicMock(spec=Collection))
        self.db.market_data_tasks.find_one.return_value = None
        self.model = MagicMock()
        self.model.describe.return_value = {'component': 'xgb_model_runtime', 'status': 'available'}
        self.reader = INPUTS.MongoFunnelInputs(self.db, model_source=self.model,
                                               normalizer=SimpleNamespace())

    def test_stored_bars_and_model_do_not_imply_complete_input_readiness(self):
        report = self.reader.preflight('2026-10-30')
        self.assertEqual(report['status'], 'unavailable')
        self.assertFalse(report['ready'])
        self.assertTrue(all(report[field] is None for field in COVERAGE))
        self.assertIn('Not measured', report['coverage_semantics'])
        self.assertIn('stock_block: missing or empty', report['blocking_reasons'])
        self.assertIn(self.model.describe.return_value, report['components'])
        self.db.stock_day.aggregate.assert_not_called()
        self.db.stock_day_qfq.aggregate.assert_not_called()
        self.db.list_collection_names.assert_called_once_with(maxTimeMS=15000)
        self.assertTrue(all(c.kwargs['maxTimeMS'] == 15000 for c in self.db.command.call_args_list))
        self.assertEqual(self.db.market_data_tasks.find_one.call_args.kwargs['max_time_ms'], 15000)

    def test_empty_database_preserves_missing_and_unknown_states(self):
        self.db.list_collection_names.return_value = []
        report = self.reader.preflight('2026-10-30')
        self.assertFalse(report['ready'])
        self.assertTrue(all(report[field] is None for field in COVERAGE))
        self.assertIn('stock_day: missing or empty', report['blocking_reasons'])
        self.db.command.assert_not_called()
        self.db.stock_day.aggregate.assert_not_called()

    def test_model_failure_and_active_collection_are_not_hidden(self):
        self.model.describe.return_value = {'component': 'xgb_model_runtime', 'status': 'unavailable',
                                            'reason': 'fixture artifact checksum mismatch'}
        self.db.market_data_tasks.find_one.return_value = {'task_id': 'fixture', 'status': 'running'}
        report = self.reader.preflight('2026-10-30')
        self.assertEqual(report['collection_task']['task_id'], 'fixture')
        self.assertTrue(any('still running' in reason for reason in report['blocking_reasons']))
        self.assertIn('xgb_model_runtime: fixture artifact checksum mismatch', report['blocking_reasons'])
        self.assertFalse(report['ready'])

    def test_invalid_date_is_rejected_before_io(self):
        for day in ('invalid', '2026-1-1'):
            with self.subTest(day=day), self.assertRaises(ValueError):
                self.reader.preflight(day)
        self.db.list_collection_names.assert_not_called()

    def test_metadata_failure_propagates_and_full_loading_remains_unimplemented(self):
        self.db.list_collection_names.side_effect = ExecutionTimeout('fixture metadata timeout')
        with self.assertRaises(ExecutionTimeout):
            self.reader.preflight('2026-10-30')
        with self.assertRaises(NotImplementedError):
            self.reader.load({}, 'fixture', None)
