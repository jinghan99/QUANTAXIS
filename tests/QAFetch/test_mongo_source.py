"""MongoDB-native funnel reader tests using mongomock."""
from datetime import date, timedelta
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

MONGO = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'mongo_source')

AS_OF = date(2026, 11, 3)


def qfq_doc(code, date_text, amount=1_000_000_000.0, adjustment='qfq'):
    return {
        'snapshot_id': 'task1', 'market': 'SH' if code.startswith('6') else 'SZ',
        'code': code, 'security_id': f"{'SH' if code.startswith('6') else 'SZ'}:{code}",
        'date': date_text, 'open': 10.0, 'high': 10.2, 'low': 9.9, 'close': 10.1,
        'vol': 1000.0, 'amount': amount, 'adjustment': adjustment,
        'algorithm': 'qa_qfq', 'anchor': '2026-11-03',
    }


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class MongoFunnelReaderTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.db.funnel_bar_snapshots.insert_one({
            '_id': 'task1', 'status': 'partial', 'as_of_date': '2026-11-03',
            'start_date': '2025-09-01', 'end_date': '2026-11-03',
            'security_count': 60, 'failed_count': 0,
            'created_at': '2026-11-03T09:00:00+00:00'})
        self.db.funnel_bars.insert_one(
            qfq_doc('600000', '2026-11-03', adjustment='raw'))
        for index in range(60):
            code = f'{600000 + index:06d}' if index < 30 else f'{1 + index:06d}'
            for day in ('2026-10-30', '2026-11-03'):
                self.db.funnel_bars.insert_one(
                    qfq_doc(code, day, amount=1_000_000_000.0 + index))
        self.db.funnel_board_definitions.insert_many([
            {'_id': 'sina:hangye_1', 'board_id': 'sina:hangye_1',
             'board_name': '半导体', 'board_type': 'industry',
             'board_code': 'hangye_1', 'active': True},
            {'_id': 'sina:gn_1', 'board_id': 'sina:gn_1',
             'board_name': '融资融券', 'board_type': 'concept',
             'board_code': 'gn_1', 'active': True},
        ])
        self.db.funnel_board_memberships.insert_many([
            {'as_of_date': '2026-11-03', 'board_id': 'sina:hangye_1',
             'board_name': '半导体', 'board_type': 'industry', 'code': '600000',
             'security_id': 'SH:600000', 'active': True},
            {'as_of_date': '2026-11-03', 'board_id': 'sina:gn_1',
             'board_name': '融资融券', 'board_type': 'concept', 'code': '600000',
             'security_id': 'SH:600000', 'active': True},
            {'as_of_date': '2026-11-03', 'board_id': 'sina:hangye_1',
             'board_name': '半导体', 'board_type': 'industry', 'code': '000001',
             'security_id': 'SZ:000001', 'active': True},
        ])
        self.db.board_flow_runs.insert_one({
            '_id': 'bf1', 'source': 'sina', 'as_of_date': '2026-11-03',
            'status': 'completed', 'created_at': '2026-11-03T08:00:00+00:00'})
        self.db.board_flow_snapshots.insert_many([
            {'source': 'sina', 'as_of_date': '2026-11-03', 'run_id': 'bf1',
             'board_name': '半导体', 'board_code': 'hangye_1',
             'board_flow_score': 75.0, 'active': True},
            {'source': 'sina', 'as_of_date': '2026-11-03', 'run_id': 'bf1',
             'board_name': '融资融券', 'board_code': 'gn_1',
             'board_flow_score': 60.0, 'active': True},
        ])
        for index in range(21):
            day = ('2026-11-03' if index == 20 else
                   (date(2026, 10, 1) + timedelta(days=index)).isoformat())
            self.db.funnel_benchmark_klines.insert_one({
                'benchmark_id': 'tencent:sh_comp', 'bar_time': day,
                'close': 3500.0 + index})
        self.db.funnel_financial_reports.insert_one({
            'security_id': 'SH:600000', 'report_date': '2026-09-30',
            'publish_date': None, 'publish_date_estimate': '2026-10-31',
            'publish_date_source': 'regulatory_deadline_estimate',
            'fiscal_period': '三季报', 'eps': 1.17, 'bps': 22.8, 'roe_pct': 4.8,
            'revenue_growth_pct': 2.0, 'profit_growth_pct': 3.0,
            'debt_ratio_pct': 91.0,
            'std': {'total_operating_rev_yoy': 2.0,
                    'net_profit_attr_parent_yoy': 3.0,
                    'debt_asset_ratio': 91.0}})
        self.reader = MONGO.MongoFunnelReader(self.db, board_flow_source='sina')

    def test_preflight_ready(self):
        report = self.reader.preflight(AS_OF)
        self.assertTrue(report['ready'], report)
        self.assertEqual(report['as_of_date'], '2026-11-03')

    def test_universe_bars_and_versions(self):
        rows = self.reader.universe(AS_OF, limit=60)
        self.assertEqual(len(rows), 60)
        bars = self.reader.bars('market.klines_1d_qfq', 'SH:600000', AS_OF, limit=200)
        self.assertEqual(bars[-1]['date'], AS_OF)
        self.assertEqual(bars[-1]['close'], 10.1)
        raw = self.reader.bars('market.klines_1d', 'SH:600000', AS_OF, limit=10)
        self.assertEqual(raw[-1]['date'], AS_OF)
        versions = self.reader.qfq_versions('SH:600000', AS_OF)
        self.assertEqual(versions, ['task1:qa_qfq'])

    def test_benchmark_and_reports(self):
        close, ma20 = self.reader.benchmark(AS_OF)
        self.assertAlmostEqual(close, 3520.0)
        self.assertAlmostEqual(ma20, 3510.5)
        reports = self.reader.reports('SH:600000', AS_OF)
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]['publish_date'], date(2026, 10, 31))
        self.assertEqual(reports[0]['std']['debt_asset_ratio'], 91.0)

    def test_boards_use_real_flow_and_membership(self):
        boards = self.reader.boards(['600000', '000001'], AS_OF)
        self.assertIn('600000', boards)
        self.assertEqual(boards['600000']['name'], '半导体')
        self.assertAlmostEqual(boards['600000']['money'], 75.0)
        self.assertFalse(boards['600000']['is_flow_proxy'])
        members = self.reader.board_members(['半导体'], date(2026, 11, 3))
        self.assertEqual(members['半导体'], ['000001', '600000'])

    def test_missing_task_is_explicit(self):
        self.db.funnel_bar_snapshots.delete_many({})
        reader = MONGO.MongoFunnelReader(self.db, board_flow_source='sina')
        report = reader.preflight(AS_OF)
        self.assertFalse(report['ready'])
        self.assertIn('funnel_bar_snapshot', report['blocking_reasons'])
        with self.assertRaises(MONGO.MongoSourceError):
            reader.universe(AS_OF)


if __name__ == '__main__':
    unittest.main()
