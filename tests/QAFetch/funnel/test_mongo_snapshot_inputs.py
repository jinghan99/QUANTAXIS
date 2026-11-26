"""MongoDB input snapshot writer/loader tests using mongomock."""
from decimal import Decimal
from unittest.mock import patch
import unittest

try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None
if mongomock is not None:
    # The project bootstrap sets MONGODB to an URI; mongomock reads that env
    # as its fake server version, so pin a valid version for tests.
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages
from tests.QAStrategy.funnel.support import (
    PARAMETERS, PACKAGES, FunnelScanner, context, market, stock,
)

SNAPSHOT = component(PACKAGES, 'QAStrategy', 'snapshot')
REPOSITORY = component(PACKAGES, 'QASU', 'input_snapshot').InputSnapshotRepository
INPUTS = component(PACKAGES, 'QAFetch', 'inputs').MongoSnapshotInputs
INDICATORS = component(PACKAGES, 'QAIndicator', 'indicators')


def repository(db, parameter_hash=None):
    return REPOSITORY(
        db,
        encode_context=SNAPSHOT.encode_context, encode_market=SNAPSHOT.encode_market,
        encode_stock=SNAPSHOT.encode_stock, decode_context=SNAPSHOT.decode_context,
        decode_market=SNAPSHOT.decode_market, decode_stock=SNAPSHOT.decode_stock,
    )


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class MongoSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = repository(self.db)
        self.context = context()
        self.market = market()
        self.stocks = [stock(security=f'SZ:{i:06d}') for i in range(1, 61)]

    def save(self, **kwargs):
        return self.repo.save(
            'snap-test', self.context, self.market, self.stocks,
            input_report={'amount_floor_yi': 1.5},
            parameter_version=PARAMETERS.version, parameter_hash=PARAMETERS.hash,
            **kwargs)

    def test_save_preflight_load_and_scan(self):
        meta = self.save()
        self.assertEqual(meta['stock_count'], 60)
        self.assertEqual(self.db.funnel_input_stocks.count_documents({'snapshot_id': 'snap-test'}), 60)
        inputs = INPUTS(self.repo, snapshot_id='snap-test')
        report = inputs.preflight()
        self.assertTrue(report['ready'])
        self.assertEqual(report['stock_count'], 60)
        context2, market2, stocks2 = inputs.load(
            {'as_of_date': self.context.as_of_date.isoformat(), 'budget_yuan': '1000000'},
            'mongo-run', PARAMETERS)
        self.assertEqual(len(stocks2), 60)
        self.assertEqual(context2.run_id, 'mongo-run')
        self.assertEqual(context2.as_of_date, self.context.as_of_date)
        self.assertEqual(market2.allowed_sectors, self.market.allowed_sectors)
        result = FunnelScanner(PARAMETERS, indicators=INDICATORS).run(
            context2, market2, stocks2,
            amount_floor_yi=report['input_report']['amount_floor_yi'])
        self.assertIn(result.status, ('completed', 'partial'))
        self.assertEqual(len(result.candidates), 60)

    def test_conflict_and_replace(self):
        self.save()
        with self.assertRaises(Exception):
            self.save()
        self.save(replace=True)
        self.assertEqual(self.db.funnel_input_snapshots.count_documents({'_id': 'snap-test'}), 1)

    def test_parameter_hash_mismatch_is_rejected(self):
        self.repo.save('snap-bad', self.context, self.market, self.stocks,
                       parameter_version='other', parameter_hash='bad',
                       input_report={'amount_floor_yi': 1.5})
        inputs = INPUTS(self.repo, snapshot_id='snap-bad')
        with self.assertRaises(ValueError):
            inputs.load({'as_of_date': self.context.as_of_date.isoformat(),
                         'budget_yuan': '1000000'}, 'bad-run', PARAMETERS)

    def test_missing_snapshot_is_unavailable(self):
        report = INPUTS(self.repo, snapshot_id='missing').preflight()
        self.assertFalse(report['ready'])
        self.assertIn('not found', ' '.join(report['blocking_reasons']))


if __name__ == '__main__':
    unittest.main()
