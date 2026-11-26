"""Insert-only index_day persistence contract."""
import unittest

import mongomock

mongomock.SERVER_VERSION = '5.0.5'

from run._bootstrap import configure_backend

# Core QA imports may inspect existing indexes; this test batch is authorized.
configure_backend('dev')
from QUANTAXIS.QASU.index_daily import IndexDailyRepository  # noqa: E402


def document(day='2026-11-06', close=3649.18, source='tdx_index_daily'):
    return {
        'symbol': '000001.SH', 'market': 'SH', 'code': '000001', 'date': day,
        'date_stamp': 0.0, 'open': 3612.15, 'high': 3660.49, 'low': 3610.2,
        'close': close, 'volume': 47704250000.0, 'amount': 772634574848.0,
        'source': source, 'name': '上证指数', 'category': '宽基',
        'units': {'price': 'CNY', 'volume': 'shares', 'amount': 'CNY'},
    }


class IndexDailyRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.database = mongomock.MongoClient().quantaxis
        self.repository = IndexDailyRepository(self.database)

    def test_insert_and_idempotent_rerun(self):
        rows = [document('2026-11-05'), document('2026-11-06')]
        receipt = self.repository.upsert(rows)
        self.assertEqual(receipt['requested'], 2)
        self.assertEqual(receipt['inserted'], 2)
        self.assertEqual(receipt['skipped'], 0)
        self.assertEqual(receipt['verified'], 2)
        self.assertEqual(receipt['first_date'], '2026-11-05')
        self.assertEqual(receipt['last_date'], '2026-11-06')

        again = self.repository.upsert(rows)
        self.assertEqual(again['inserted'], 0)
        self.assertEqual(again['skipped'], 2)
        self.assertEqual(again['verified'], 2)

    def test_existing_alpha300_row_is_not_overwritten(self):
        self.database.index_day.insert_one(document('2026-10-23', close=3690.48,
                                                    source='alpha300_index_daily'))
        receipt = self.repository.upsert([document('2026-10-23', close=3690.49)])
        self.assertEqual(receipt['inserted'], 0)
        self.assertEqual(receipt['skipped'], 1)
        stored = self.database.index_day.find_one({'symbol': '000001.SH', 'date': '2026-10-23'})
        self.assertEqual(stored['source'], 'alpha300_index_daily')
        self.assertEqual(stored['close'], 3690.48)

    def test_existing_row_is_verified_without_value_rewrite(self):
        self.database.index_day.insert_one(document('2026-10-23', close=100.0))
        receipt = self.repository.upsert([document('2026-10-23', close=200.0)])
        self.assertEqual(receipt['inserted'], 0)
        self.assertEqual(receipt['verified'], 1)
        self.assertEqual(receipt['mismatched'], [])
        stored = self.database.index_day.find_one({'symbol': '000001.SH', 'date': '2026-10-23'})
        self.assertEqual(stored['close'], 100.0)

    def test_empty_rows_rejected(self):
        with self.assertRaises(ValueError):
            self.repository.upsert([])


if __name__ == '__main__':
    unittest.main()
