"""Insert-only Alpha300 persistence contract."""
import importlib.util
import sys
import unittest
from pathlib import Path

import mongomock

ROOT = Path(__file__).resolve().parents[2]


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


writer = load_module('alpha300_kline_writer', 'QUANTAXIS/QASU/alpha300/writer.py')
DAY = '2016-01-04'


def document(market='SZ', code='000001', close=10.5, vol=1448805.6,
             amount=1628277200.0):
    return {
        'market': market, 'code': code, 'security_id': f'{market}:{code}',
        'date': DAY, 'date_stamp': 1451836800.0,
        'open': 10.0, 'high': 11.0, 'low': 9.5, 'close': close,
        'vol': vol, 'amount': amount, 'adjustment': 'raw',
        'source': 'alpha300_kline_daily_unadjusted',
        'units': {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'},
        'source_file': '/tmp/data.parquet', 'fetched_at': '2026-11-10T00:00:00+00:00',
        'content_hash': 'a' * 64,
    }


class Alpha300RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.database = mongomock.MongoClient().quantaxis
        self.database.stock_day.create_index(
            [('market', 1), ('code', 1), ('date', 1)], unique=True)
        self.repository = writer.Alpha300Repository(self.database, batch_size=1)

    def test_insert_missing_never_overwrites(self):
        self.database.stock_day.insert_one(document(close=10.5))
        receipt = self.repository.insert_missing(
            DAY, [document(close=99.0), document(market='SH', code='600000')])
        self.assertEqual(receipt['requested'], 2)
        self.assertEqual(receipt['skipped_existing'], 1)
        self.assertEqual(receipt['inserted'], 1)
        self.assertTrue(receipt['count_consistent'])
        self.assertEqual(receipt['sampled'], 1)
        stored = self.database.stock_day.find_one({'market': 'SZ', 'code': '000001'})
        self.assertEqual(stored['close'], 10.5)
        self.assertEqual(self.database.stock_day.count_documents({'date': DAY}), 2)

    def test_rerun_is_idempotent(self):
        rows = [document(), document(market='SH', code='600000')]
        self.repository.insert_missing(DAY, rows)
        again = self.repository.insert_missing(DAY, rows)
        self.assertEqual(again['inserted'], 0)
        self.assertEqual(again['skipped_existing'], 2)
        self.assertEqual(again['duplicate_race'], 0)
        self.assertEqual(self.database.stock_day.count_documents({'date': DAY}), 2)

    def test_existing_keys_are_market_scoped(self):
        self.database.stock_day.insert_one(document())
        self.assertEqual(self.repository.existing_keys(DAY), {('SZ', '000001')})

    def test_readback_mismatch_is_rejected(self):
        rows = [document()]
        self.repository.insert_missing(DAY, rows)
        self.database.stock_day.update_one(
            {'market': 'SZ', 'code': '000001'}, {'$set': {'close': 1.0}})
        with self.assertRaises(writer.WriterError):
            self.repository.verify(DAY, rows)

    def test_empty_batch_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repository.insert_missing(DAY, [])


if __name__ == '__main__':
    unittest.main()
