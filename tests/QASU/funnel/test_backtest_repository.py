"""Backtest persistence contract tests with mongomock."""
import unittest

try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

PACKAGES = load_funnel_packages(('QAStrategy', 'QASU'))
STORAGE = component(PACKAGES, 'QASU', 'backtest_repository')
BACKTEST = component(PACKAGES, 'QAStrategy', 'backtest')


def trade(**changes):
    base = {
        'run_id': 'r' * 32, 'security_id': 'SH:600000', 'horizon': 1,
        'entry_date': '2026-11-05', 'exit_date': '2026-11-06',
        'cost_version': 'cost_15bp', 'signal': 'buy', 'status': 'matured',
        'as_of_date': '2026-11-03', 'return_net': 0.01,
    }
    return dict(base, **changes)


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class BacktestRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repository = STORAGE.BacktestRepository(self.db)
        self.repository.initialize()

    def test_upsert_is_idempotent_on_the_trade_key(self):
        self.assertEqual(self.repository.upsert_trades([trade()]), 1)
        self.repository.upsert_trades([trade(return_net=0.03, status='matured')])
        self.assertEqual(self.repository.trades_collection.count_documents({}), 1)
        row = self.repository.trades_collection.find_one({}, {'_id': 0})
        self.assertAlmostEqual(row['return_net'], 0.03)
        self.assertIn('created_at', row)
        self.assertIn('updated_at', row)

    def test_filters_and_summary(self):
        self.repository.upsert_trades([
            trade(), trade(security_id='SZ:000001', return_net=-0.02),
            trade(horizon=3, exit_date='2026-11-09', return_net=0.05),
            trade(signal='watch', security_id='SH:600001', return_net=0.01),
        ])
        rows = self.repository.trades(run_id='r' * 32, signal='buy', horizon=1)
        self.assertEqual(len(rows), 2)
        result = BACKTEST.summarize(rows)
        self.assertEqual(result['matured_rows'], 2)
        self.assertEqual(result['groups'][0]['win_rate'], 0.5)

    def test_refresh_record_is_persisted(self):
        run_id = self.repository.record_refresh({'scope': {'run_ids': ['r' * 32]},
                                                 'summary': {'matured_rows': 1}})
        self.assertTrue(run_id.startswith('bt_'))
        self.assertEqual(self.repository.latest_refresh()['_id'], run_id)


if __name__ == '__main__':
    unittest.main()
