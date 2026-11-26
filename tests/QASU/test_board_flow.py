"""Board fund-flow Mongo persistence tests using mongomock."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

FETCH = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'board_flow')
REPO = component(load_funnel_packages(('QASU',)), 'QASU', 'board_flow').BoardFlowRepository


def rows():
    return [
        FETCH.BoardFlowRow(
            board_name='半导体', board_code='hangye_1', board_type='industry',
            pct_change=1.25, main_net_inflow=200_000_000.0,
            main_net_inflow_ratio_pct=11.11, amount=1_800_000_000.0, rank=1,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00'),
        FETCH.BoardFlowRow(
            board_name='银行', board_code='hangye_2', board_type='industry',
            pct_change=-0.5, main_net_inflow=-100_000_000.0,
            main_net_inflow_ratio_pct=-8.33, amount=1_100_000_000.0, rank=2,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00'),
    ]


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class BoardFlowRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = REPO(self.db)
        self.repo.initialize()

    def test_save_read_and_score(self):
        receipt = self.repo.save(rows(), source='sina',
                                 observed_at='2026-11-03T02:00:00+00:00')
        self.assertEqual(receipt['saved_count'], 2)
        result = self.repo.latest(as_of_date='2026-11-03', source='sina')
        self.assertEqual(len(result), 2)
        by_name = {item['board_name']: item for item in result}
        self.assertAlmostEqual(by_name['半导体']['board_flow_score'], 55.0)
        self.assertAlmostEqual(by_name['银行']['board_flow_score'], 47.5)
        self.assertFalse(by_name['半导体']['is_proxy'])
        self.assertEqual(by_name['半导体']['trade_date'], None)
        self.assertEqual(by_name['半导体']['trade_date_source'], 'not_reported')

    def test_save_is_idempotent_by_identity(self):
        self.repo.save(rows(), source='sina', observed_at='2026-11-03T02:00:00+00:00',
                       run_id='run-1')
        self.repo.save(rows(), source='sina', observed_at='2026-11-03T02:00:00+00:00',
                       run_id='run-1')
        self.assertEqual(self.db.board_flow_snapshots.count_documents({}), 2)
        self.assertEqual(self.db.board_source_snapshots.count_documents({}), 2)
        self.assertEqual(self.db.board_flow_runs.count_documents({}), 1)

    def test_no_rows_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save([], source='sina', observed_at='2026-11-03T02:00:00+00:00')

    def test_source_quality_is_stored_consistently(self):
        self.repo.save(rows(), source='sina',
                       observed_at='2026-11-03T02:00:00+00:00',
                       source_quality='partial', run_id='run-q')
        raw = self.db.board_source_snapshots.find_one({'board_name': '半导体'})
        normalized = self.db.board_flow_snapshots.find_one({'board_name': '半导体'})
        self.assertEqual(raw['source_quality'], 'partial')
        self.assertEqual(normalized['source_quality'], 'partial')

    def test_missing_real_flow_is_rejected(self):
        data = [FETCH.BoardFlowRow(
            board_name='无净流入', board_code='none', board_type='industry',
            pct_change=0.0, main_net_inflow=None,
            main_net_inflow_ratio_pct=None, amount=0.0, rank=1,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00')]
        with self.assertRaises(ValueError):
            self.repo.save(data, source='sina',
                           observed_at='2026-11-03T02:00:00+00:00')
        self.assertEqual(self.db.board_flow_snapshots.count_documents({}), 0)

    def test_ambiguous_board_name_across_types_is_rejected(self):
        data = rows()[:1] + [FETCH.BoardFlowRow(
            board_name='半导体', board_code='gn_semi', board_type='concept',
            pct_change=0.0, main_net_inflow=0.0,
            main_net_inflow_ratio_pct=0.0, amount=0.0, rank=1,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00')]
        with self.assertRaises(ValueError):
            self.repo.save(data, source='sina',
                           observed_at='2026-11-03T02:00:00+00:00')

    def test_run_readback(self):
        receipt = self.repo.save(rows(), source='sina',
                                 observed_at='2026-11-03T02:00:00+00:00')
        run = self.repo.run(receipt['_id'])
        self.assertEqual(run['saved_count'], 2)
        self.assertEqual(run['source'], 'sina')

    def test_recollection_supersedes_prior_run(self):
        first = self.repo.save(rows(), source='sina',
                               observed_at='2026-11-03T02:00:00+00:00')
        second = self.repo.save(rows(), source='sina',
                                observed_at='2026-11-03T07:30:00+00:00')
        self.assertEqual(second['revision'], 2)
        self.assertEqual(second['supersedes'], [first['_id']])
        old = self.repo.run(first['_id'])
        self.assertEqual(old['status'], 'superseded')
        self.assertEqual(old['superseded_by'], second['_id'])
        self.assertEqual(self.db.board_flow_snapshots.count_documents({}), 2)
        self.assertEqual(self.repo.latest(as_of_date='2026-11-03')[0]['observed_at'],
                         '2026-11-03T07:30:00+00:00')

    def test_partial_recollection_reads_latest_run_only(self):
        first = rows() + [FETCH.BoardFlowRow(
            board_name='旧概念', board_code='gn_old', board_type='concept',
            pct_change=0.0, main_net_inflow=0.0,
            main_net_inflow_ratio_pct=0.0, amount=0.0, rank=1,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00')]
        self.repo.save(first, source='sina',
                       observed_at='2026-11-03T02:00:00+00:00', run_id='run-1')
        self.repo.save(rows()[:1], source='sina',
                       observed_at='2026-11-03T07:30:00+00:00', run_id='run-2')
        active = self.repo.latest(as_of_date='2026-11-03', source='sina')
        self.assertEqual([item['board_name'] for item in active], ['半导体'])
        self.assertEqual(active[0]['run_id'], 'run-2')

    def test_board_absent_from_new_run_is_deactivated(self):
        first = rows() + [FETCH.BoardFlowRow(
            board_name='旧板块', board_code='old', board_type='industry',
            pct_change=0.0, main_net_inflow=0.0,
            main_net_inflow_ratio_pct=0.0, amount=0.0, rank=3,
            provider='sina.MoneyFlow.ssl_bkzj_bk', source='sina',
            observed_at='2026-11-03T02:00:00+00:00')]
        self.repo.save(first, source='sina',
                       observed_at='2026-11-03T02:00:00+00:00', run_id='run-1')
        second = self.repo.save(rows(), source='sina',
                                observed_at='2026-11-03T07:30:00+00:00',
                                run_id='run-2')
        self.assertEqual(second['saved_count'], 2)
        active = self.repo.latest(as_of_date='2026-11-03')
        self.assertEqual({item['board_name'] for item in active}, {'半导体', '银行'})
        stale = self.db.board_flow_snapshots.find_one({'board_name': '旧板块'})
        self.assertFalse(stale['active'])
        self.assertEqual(stale['superseded_by'], 'run-2')


if __name__ == '__main__':
    unittest.main()
