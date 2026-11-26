"""Board definition/membership Mongo persistence tests using mongomock."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

FETCH = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'board_data')
REPO = component(load_funnel_packages(('QASU',)), 'QASU', 'board_data').BoardDataRepository


def definitions():
    return [
        FETCH.BoardDefinitionRow(
            board_id='sina:hangye_1', board_name='半导体', board_type='industry',
            board_code='hangye_1', source='sina', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
        FETCH.BoardDefinitionRow(
            board_id='sina:gn_1', board_name='融资融券', board_type='concept',
            board_code='gn_1', source='sina', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
    ]


def memberships(as_of='2026-11-03'):
    return [
        FETCH.BoardMembershipRow(
            as_of_date=as_of, board_id='sina:hangye_1', board_name='半导体',
            board_type='industry', security_id='SH:600000', code='600000',
            exchange='SH', source='sina', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
        FETCH.BoardMembershipRow(
            as_of_date=as_of, board_id='sina:hangye_1', board_name='半导体',
            board_type='industry', security_id='SZ:300400', code='300400',
            exchange='SZ', source='sina', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
        FETCH.BoardMembershipRow(
            as_of_date=as_of, board_id='sina:gn_1', board_name='融资融券',
            board_type='concept', security_id='SH:600000', code='600000',
            exchange='SH', source='sina', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
    ]


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class BoardDataRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = REPO(self.db)
        self.repo.initialize()

    def test_save_readback_and_idempotency(self):
        receipt = self.repo.save(definitions(), memberships(), source='sina',
                                 as_of_date='2026-11-03',
                                 observed_at='2026-11-03T08:00:00+00:00',
                                 run_id='bd-1')
        self.assertEqual(receipt['definition_count'], 2)
        self.assertEqual(receipt['membership_count'], 3)
        self.assertEqual(receipt['board_count'], 2)
        self.assertEqual(len(self.repo.definitions()), 2)
        self.assertEqual(len(self.repo.memberships('2026-11-03')), 3)
        self.repo.save(definitions(), memberships(), source='sina',
                       as_of_date='2026-11-03',
                       observed_at='2026-11-03T08:00:00+00:00', run_id='bd-1')
        self.assertEqual(self.db.funnel_board_definitions.count_documents({}), 2)
        self.assertEqual(self.db.funnel_board_memberships.count_documents({}), 3)

    def test_new_run_deactivates_stale_memberships(self):
        self.repo.save(definitions(), memberships(), source='sina',
                       as_of_date='2026-11-03',
                       observed_at='2026-11-03T08:00:00+00:00', run_id='bd-1')
        second = self.repo.save(definitions(), memberships()[:1], source='sina',
                                as_of_date='2026-11-03',
                                observed_at='2026-11-03T09:00:00+00:00',
                                run_id='bd-2')
        self.assertEqual(second['revision'], 2)
        self.assertEqual(second['supersedes'], ['bd-1'])
        active = self.repo.memberships('2026-11-03')
        self.assertEqual([row['security_id'] for row in active], ['SH:600000'])
        self.assertEqual(active[0]['run_id'], 'bd-2')
        stale = self.db.funnel_board_memberships.find_one({'security_id': 'SZ:300400'})
        self.assertFalse(stale['active'])

    def test_as_of_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save(definitions(), memberships('2026-11-02'), source='sina',
                           as_of_date='2026-11-03',
                           observed_at='2026-11-03T08:00:00+00:00')

    def test_empty_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save([], memberships(), source='sina',
                           as_of_date='2026-11-03',
                           observed_at='2026-11-03T08:00:00+00:00')
        with self.assertRaises(ValueError):
            self.repo.save(definitions(), [], source='sina',
                           as_of_date='2026-11-03',
                           observed_at='2026-11-03T08:00:00+00:00')


if __name__ == '__main__':
    unittest.main()
