"""Optional live read-only test for a real MongoDB frozen input snapshot."""
import os
import unittest

from run._funnel_packages import component, load_funnel_packages

PACKAGES = load_funnel_packages()
SNAPSHOT = component(PACKAGES, 'QAStrategy', 'snapshot')
REPOSITORY = component(PACKAGES, 'QASU', 'input_snapshot').InputSnapshotRepository
INPUTS = component(PACKAGES, 'QAFetch', 'inputs').MongoSnapshotInputs
PARAMETERS = PACKAGES['QAStrategy'].FunnelParameters.load()
SCANNER = PACKAGES['QAStrategy'].FunnelScanner
INDICATORS = component(PACKAGES, 'QAIndicator', 'indicators')


@unittest.skipUnless(os.getenv('QA_MONGO_SNAPSHOT_ID'), 'QA_MONGO_SNAPSHOT_ID not configured')
class MongoSnapshotLiveTests(unittest.TestCase):
    def test_real_snapshot_load_and_scan(self):
        from run._bootstrap import load_database_uri
        from pymongo import MongoClient
        client = MongoClient(load_database_uri(None), serverSelectionTimeoutMS=5000,
                             connectTimeoutMS=5000, socketTimeoutMS=20000,
                             appname='quantaxis-funnel-snapshot-test')
        try:
            repo = REPOSITORY(
                client.quantaxis,
                encode_context=SNAPSHOT.encode_context, encode_market=SNAPSHOT.encode_market,
                encode_stock=SNAPSHOT.encode_stock, decode_context=SNAPSHOT.decode_context,
                decode_market=SNAPSHOT.decode_market, decode_stock=SNAPSHOT.decode_stock)
            inputs = INPUTS(repo, snapshot_id=os.environ['QA_MONGO_SNAPSHOT_ID'])
            report = inputs.preflight()
            self.assertTrue(report['ready'], report)
            self.assertEqual(report['stock_count'], 493)
            context, market, stocks = inputs.load(
                {'as_of_date': report['as_of_date'], 'budget_yuan': '1000000'},
                'live-mongo-test', PARAMETERS)
            self.assertEqual(len(stocks), 493)
            result = SCANNER(PARAMETERS, indicators=INDICATORS).run(
                context, market, stocks,
                amount_floor_yi=report['input_report'].get('amount_floor_yi'))
            self.assertEqual(len(result.candidates), 493)
            self.assertIn(result.status, ('completed', 'partial'))
        finally:
            client.close()


if __name__ == '__main__':
    unittest.main()
