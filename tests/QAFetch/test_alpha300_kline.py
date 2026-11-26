"""Alpha300 reader validation and unit-conversion contract."""
import importlib.util
import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


kline = load_module('alpha300_kline_reader', 'QUANTAXIS/QAFetch/alpha300/kline.py')


def frame(**overrides):
    row = {'symbol': '000001.SZ', 'time': pd.Timestamp('2016-01-04'),
           'open': 10.0, 'high': 11.0, 'low': 9.5, 'close': 10.5,
           'volume': 144880560.0, 'amount': 162827.72}
    row.update(overrides)
    return pd.DataFrame([row])


class NormalizeTests(unittest.TestCase):
    def test_identity_units_and_timestamp(self):
        result = kline.normalize_frame('2016-01-04', frame(), '/tmp/data.parquet',
                                       fetched_at='2026-11-10T00:00:00+00:00')
        self.assertEqual(result.skipped_suspended, 0)
        self.assertEqual(result.fractional_lots, 1)
        document = result.rows[0]
        self.assertEqual(document['market'], 'SZ')
        self.assertEqual(document['code'], '000001')
        self.assertEqual(document['security_id'], 'SZ:000001')
        self.assertEqual(document['date'], '2016-01-04')
        self.assertEqual(document['date_stamp'], 1451836800.0)
        self.assertEqual(document['vol'], 1448805.6)
        self.assertEqual(document['amount'], 1628277200.0)
        self.assertEqual(document['adjustment'], 'raw')
        self.assertEqual(document['source'], kline.SOURCE)
        self.assertEqual(document['units'],
                         {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'})
        self.assertEqual(len(document['content_hash']), 64)

    def test_zero_volume_placeholder_is_skipped(self):
        suspended = frame(volume=0.0, amount=0.0)
        traded = frame(symbol='600000.SH')
        parsed = kline.normalize_frame(
            '2016-01-04', pd.concat([suspended, traded], ignore_index=True),
            '/tmp/data.parquet')
        self.assertEqual(parsed.skipped_suspended, 1)
        self.assertEqual([row['security_id'] for row in parsed.rows], ['SH:600000'])

    def test_invalid_ohlc_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', frame(high=10.2), '/tmp/data.parquet')

    def test_nonfinite_close_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', frame(close=float('nan')), '/tmp/data.parquet')

    def test_negative_volume_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', frame(volume=-1.0), '/tmp/data.parquet')

    def test_partition_date_mismatch_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-05', frame(), '/tmp/data.parquet')

    def test_duplicate_symbol_is_rejected(self):
        duplicated = pd.concat([frame(), frame()], ignore_index=True)
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', duplicated, '/tmp/data.parquet')

    def test_bad_symbol_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', frame(symbol='000001'), '/tmp/data.parquet')

    def test_missing_column_is_rejected(self):
        with self.assertRaises(kline.Alpha300Error):
            kline.normalize_frame('2016-01-04', frame().drop(columns=['amount']),
                                  '/tmp/data.parquet')


class PartitionTests(unittest.TestCase):
    def test_range_filter_and_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            for stamp in ('20160104', '20160105'):
                partition = Path(folder) / '1_kline_data' / 'daily_unadjusted' / f'dt={stamp}'
                partition.mkdir(parents=True)
                data = frame()
                data['time'] = pd.Timestamp(f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}')
                data.to_parquet(partition / 'data.parquet')
            listed = kline.partitions(folder, '2016-01-05', '2016-01-05')
            self.assertEqual([item.day for item in listed], ['2016-01-05'])
            parsed = kline.read_partition(listed[0])
            self.assertEqual(parsed.day, '2016-01-05')
            self.assertEqual(len(parsed.rows), 1)

    def test_missing_range_is_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(kline.Alpha300Error):
                kline.partitions(folder, '2016-01-04', '2016-01-04')


if __name__ == '__main__':
    unittest.main()
