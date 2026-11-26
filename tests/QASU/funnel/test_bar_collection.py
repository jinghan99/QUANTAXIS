"""Funnel bar repository tests using mongomock."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

REPO = component(load_funnel_packages(('QASU',)), 'QASU',
                 'bar_collection').FunnelBarRepository


def bar(security_id, day, adjustment):
    market, code = security_id.split(':')
    return {
        'snapshot_id': 'snap1', 'security_id': security_id,
        'market': market, 'code': code, 'date': day,
        'open': 10.0, 'high': 10.2, 'low': 9.9, 'close': 10.1,
        'vol': 1000.0, 'amount': 1_000_000.0, 'adjustment': adjustment,
        'source': 'TDX', 'content_hash': f'{security_id}:{day}:{adjustment}',
    }


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class FunnelBarRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = REPO(self.db)
        self.repo.initialize()

    def test_save_and_read_window(self):
        rows = [bar('SH:600000', '2026-11-02', 'raw'),
                bar('SH:600000', '2026-11-03', 'raw')]
        result = self.repo.save_bars('snap1', rows, 'raw')
        self.assertEqual(result['verified'], 2)
        readback = self.repo.read_window('snap1', 'SH:600000', 'raw')
        self.assertEqual([row['date'] for row in readback],
                         ['2026-11-02', '2026-11-03'])
        self.assertEqual(self.db.funnel_bars.count_documents({}), 2)

    def test_idempotent_by_snapshot_identity(self):
        rows = [bar('SH:600000', '2026-11-03', 'raw')]
        self.repo.save_bars('snap1', rows, 'raw')
        second = self.repo.save_bars('snap1', rows, 'raw')
        self.assertEqual(second['verified'], 1)
        self.assertEqual(self.db.funnel_bars.count_documents({}), 1)

    def test_conflicting_content_hash_is_rejected(self):
        self.repo.save_bars('snap1', [bar('SH:600000', '2026-11-03', 'raw')], 'raw')
        changed = bar('SH:600000', '2026-11-03', 'raw')
        changed['content_hash'] = 'different'
        with self.assertRaises(Exception):
            self.repo.save_bars('snap1', [changed], 'raw')

    def test_verify_window_checks_count_and_bounds(self):
        rows = [bar('SH:600000', '2026-11-02', 'raw'),
                bar('SH:600000', '2026-11-03', 'raw')]
        self.repo.save_bars('snap1', rows, 'raw')
        count = self.repo.verify_window(
            'snap1', 'SH:600000', 'raw', ['2026-11-02', '2026-11-03'])
        self.assertEqual(count, 2)
        with self.assertRaises(Exception):
            self.repo.verify_window('snap1', 'SH:600000', 'raw',
                                    ['2026-11-02'])

    def test_snapshot_metadata(self):
        self.repo.save_snapshot('snap1', as_of_date='2026-11-03',
                                security_count=2, status='completed')
        row = self.db.funnel_bar_snapshots.find_one({'_id': 'snap1'})
        self.assertEqual(row['as_of_date'], '2026-11-03')
        self.assertEqual(row['security_count'], 2)


if __name__ == '__main__':
    unittest.main()
