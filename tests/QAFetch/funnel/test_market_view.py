"""Stock market view contracts: snapshot-bound bars, quote and timeline."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from tests.QAStrategy.funnel.support import PACKAGES, component

MARKET = component(PACKAGES, 'QAFetch', 'market_view')
RUN = 'a' * 32
SNAPSHOT = 'b' * 32


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class StockViewTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.db.stock_list.insert_one({'market': 'SZ', 'code': '300390', 'name': '天华新能'})
        self.db.funnel_bar_snapshots.insert_one({
            '_id': SNAPSHOT, 'as_of_date': '2026-11-04', 'status': 'partial',
            'security_count': 5578, 'failed_count': 3})
        self.db.funnel_scan_runs.insert_one({
            '_id': RUN, 'run_id': RUN, 'environment': 'dev', 'status': 'partial',
            'phase': 'finished', 'parameter_version': 'qa_funnel_source_parity_v1',
            'parameter_hash': '1' * 64, 'created_at': '2026-11-04T09:26:50+00:00',
            'parameters': {'as_of_date': '2026-11-04', 'target_date': '2026-11-05'},
            'preflight': {'components': [{'component': 'funnel_bar_snapshot',
                                          'snapshot_id': SNAPSHOT}]}})
        self.db.funnel_scan_candidates.insert_one({
            'run_id': RUN, 'environment': 'dev', 'security_id': 'SZ:300390',
            'name': '天华新能', 'sector': '锂矿', 'signal': 'watch', 'status': 'evaluated',
            'scores': {'total': 54.5, 'probability': 70.0}, 'reasons': ['watch_potential'],
            'details': {'raw_close': 37.44, 'pct_change': 4.72,
                        'model_version': 'xgb_test', 'calibration_version': 'fixture',
                        'adjusted_price_plan': {'entry_price': 33.46, 'stop_loss': 32.47,
                                                'target_price': 49.48}}})
        for index, close in enumerate((35.75, 37.44)):
            for adjustment in ('qfq', 'raw'):
                self.db.funnel_bars.insert_one({
                    'snapshot_id': SNAPSHOT, 'security_id': 'SZ:300390',
                    'date': f'2026-11-0{3 + index}', 'adjustment': adjustment,
                    'open': close - 1, 'high': close + 0.2, 'low': close - 1.3,
                    'close': close, 'vol': 1000.0, 'amount': close * 100000,
                    'adj': 1.0, 'anchor': '2026-11-04', 'algorithm': 'fixture'})

    def test_bars_are_snapshot_bound_and_ordered(self):
        result = MARKET.stock_bars(self.db, 'SZ:300390', run_id=RUN, adjustment='qfq')
        self.assertEqual([row['date'] for row in result['bars']], ['2026-11-03', '2026-11-04'])
        self.assertEqual(result['bars'][-1]['close'], 37.44)
        self.assertEqual(result['snapshot_id'], SNAPSHOT)

    def test_summary_uses_raw_quote_and_latest_candidate(self):
        result = MARKET.stock_summary(self.db, 'SZ:300390', run_id=RUN)
        self.assertEqual(result['name'], '天华新能')
        self.assertEqual(result['quote']['raw_close'], 37.44)
        self.assertAlmostEqual(result['quote']['pct_change'], 4.7273, places=3)
        self.assertEqual(result['strategy']['model_version'], 'xgb_test')

    def test_timeline_and_snapshot(self):
        items = MARKET.stock_timeline(self.db, 'SZ:300390')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['signal'], 'watch')
        snapshot = MARKET.stock_snapshot(self.db, 'SZ:300390', RUN)
        self.assertEqual(snapshot['candidate']['scores']['total'], 54.5)


if __name__ == '__main__':
    unittest.main()
