"""Strict PIT audit receipt persistence tests."""
import unittest

try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

STORAGE = component(load_funnel_packages(('QASU',)), 'QASU', 'pit_repository')


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class PitRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repository = STORAGE.PitAuditRepository(self.db)
        self.repository.initialize()

    def test_upsert_is_idempotent_per_run_asof(self):
        self.repository.upsert({'run_id': 'r' * 32, 'as_of_date': '2026-11-06',
                                'ready': False, 'status': 'unavailable',
                                'blocking_reasons': ['missing flow']})
        self.repository.upsert({'run_id': 'r' * 32, 'as_of_date': '2026-11-06',
                                'ready': True, 'status': 'ready',
                                'blocking_reasons': []})
        self.assertEqual(self.repository.collection.count_documents({}), 1)
        latest = self.repository.latest('r' * 32)
        self.assertTrue(latest['ready'])
        self.assertTrue(latest['created_at'])

    def test_asof_only_audit_is_kept_separately(self):
        self.repository.upsert({'run_id': None, 'as_of_date': '2026-11-06',
                                'ready': True, 'status': 'ready'})
        self.assertIsNone(self.repository.latest('r' * 32))
        self.assertTrue(self.repository.latest(as_of_date='2026-11-06')['ready'])


if __name__ == '__main__':
    unittest.main()
