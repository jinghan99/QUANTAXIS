"""Strict PIT audit tests with mongomock fixtures."""
import unittest

try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

PIT = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'pit')
AS_OF = '2026-11-06'


def seed(db):
    db.funnel_bar_snapshots.insert_one({
        '_id': 'snap1', 'as_of_date': AS_OF, 'status': 'partial',
        'security_count': 5000, 'failed_count': 2,
        'created_at': '2026-11-06T08:00:00+00:00'})
    db.funnel_bars.insert_one({
        'snapshot_id': 'snap1', 'date': AS_OF, 'adjustment': 'qfq',
        'security_id': 'SH:600000', 'amount': 1.0})
    db.funnel_board_memberships.insert_many([
        {'as_of_date': AS_OF, 'security_id': f'SH:{i:06d}', 'board_id': 'b1',
         'active': True} for i in range(1001)])
    db.funnel_board_data_runs.insert_one({
        'as_of_date': AS_OF, 'status': 'completed', 'board_count': 300,
        'created_at': '2026-11-06T08:00:00+00:00'})
    db.board_flow_runs.insert_one({
        'as_of_date': AS_OF, 'status': 'completed', 'source': 'sina',
        'created_at': '2026-11-06T08:00:00+00:00'})
    db.board_flow_snapshots.insert_many([
        {'as_of_date': AS_OF, 'source': 'sina', 'board_name': f'b{i}',
         'is_proxy': False, 'coverage_ratio': 1.0, 'active': True} for i in range(60)])
    db.funnel_financial_reports.insert_many([
        {'security_id': f'SH:{i:06d}', 'publish_date_estimate': '2026-04-30',
         'report_date': '2025-12-31'} for i in range(1001)])
    db.funnel_benchmark_klines.insert_many([
        {'benchmark_id': 'tencent:sh_comp', 'bar_time': f'2026-10-{i:02d}',
         'close': 3600.0 + i} for i in range(1, 21)])
    db.funnel_benchmark_klines.insert_one({
        'benchmark_id': 'tencent:sh_comp', 'bar_time': AS_OF, 'close': 3649.18})
    db.trading_calendar_days.insert_many([
        {'environment': 'dev', 'market': 'SH', 'date': f'2026-{1 + i // 28:02d}-{1 + i % 28:02d}'}
        for i in range(200)])
    db.stock_day_qfq_canonical.insert_many([
        {'security_id': f'SH:{i:06d}', 'status': 'completed', 'last_date': AS_OF}
        for i in range(1001)])
    db.funnel_model_versions.insert_one({
        'model_version': 'm1',
        'manifest': {'training_end_date_upper_bound': '2026-09-01',
                     'availability_date': '2026-09-01', 'production_eligible': False}})


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class PitAuditTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        seed(self.db)
        self.auditor = PIT.PitAuditor(self.db)

    def test_ready_when_all_components_are_pit_available(self):
        report = self.auditor.audit(AS_OF)
        self.assertTrue(report['ready'])
        self.assertEqual(report['data_mode'], 'pit')
        self.assertEqual(report['blocking_reasons'], [])

    def test_proxy_flow_blocks_strict_pit(self):
        self.db.board_flow_snapshots.update_many({}, {'$set': {'is_proxy': True}})
        report = self.auditor.audit(AS_OF)
        self.assertFalse(report['ready'])
        self.assertTrue(any('proxy' in reason for reason in report['blocking_reasons']))

    def test_running_run_is_pending_not_a_model_or_scope_error(self):
        self.db.funnel_scan_runs.insert_one({
            'run_id': 'r' * 32, 'environment': 'dev', 'status': 'running',
            'parameters': {'as_of_date': AS_OF}, 'result': {}})
        report = self.auditor.audit_run('r' * 32)
        self.assertFalse(report['ready'])
        self.assertEqual(report['status'], 'pending')
        self.assertIn('still running', ' '.join(report['blocking_reasons']))
        self.assertNotIn('no model version', ' '.join(report['blocking_reasons']))
        self.assertNotIn('limited/smoke', ' '.join(report['blocking_reasons']))

    def test_missing_model_lineage_blocks_run(self):
        run = {'run_id': 'r' * 32, 'parameters': {'as_of_date': AS_OF},
               'parameter_version': 'v1', 'parameter_hash': 'h',
               'result': {'candidate_count': 5000}}
        report = self.auditor.audit(AS_OF, run=run, candidates=[])
        self.assertFalse(report['ready'])
        self.assertIn('no model version', ' '.join(report['blocking_reasons']))

    def test_model_training_end_must_precede_as_of(self):
        self.db.funnel_model_versions.update_one(
            {'model_version': 'm1'},
            {'$set': {'manifest.training_end_date_upper_bound': AS_OF}})
        run = {'run_id': 'r' * 32, 'parameters': {'as_of_date': AS_OF},
               'parameter_version': 'v1', 'parameter_hash': 'h',
               'result': {'candidate_count': 5000, 'model_version': 'm1'}}
        report = self.auditor.audit(AS_OF, run=run, candidates=[])
        self.assertFalse(report['ready'])
        self.assertIn('training end', ' '.join(report['blocking_reasons']))


if __name__ == '__main__':
    unittest.main()
