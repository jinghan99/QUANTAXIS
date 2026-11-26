"""TDX index normalization and unit contract."""
import unittest

from run._bootstrap import configure_backend

# Core QA imports may inspect existing indexes; this test batch is authorized.
configure_backend('dev')
from QUANTAXIS.QAFetch.tdx_index import (  # noqa: E402
    HEADLINE, IndexSourceError, index_document, normalize_index_bars,
)

DEFINITION = HEADLINE[0]


def protocol_row(day='2026-11-06', close=3649.18, vol=4770425, amount=772634574848.0):
    return {
        'datetime': day + ' 15:00', 'open': 3612.15, 'high': 3660.49,
        'low': 3610.2, 'close': close, 'vol': vol, 'amount': amount,
    }


class TdxIndexTests(unittest.TestCase):
    def test_document_maps_definition_and_converts_lots_to_shares(self):
        document = index_document(DEFINITION, protocol_row(), ('shtdx.gtjas.com', 7709))
        self.assertEqual(document['symbol'], '000001.SH')
        self.assertEqual(document['market'], 'SH')
        self.assertEqual(document['code'], '000001')
        self.assertEqual(document['name'], '上证指数')
        self.assertEqual(document['source'], 'tdx_index_daily')
        self.assertEqual(document['volume'], 4770425 * 10000)
        self.assertEqual(document['amount'], 772634574848.0)
        self.assertEqual(document['units'],
                         {'price': 'CNY', 'volume': 'shares', 'amount': 'CNY'})

    def test_window_filter_duplicate_and_order(self):
        rows = normalize_index_bars(
            [protocol_row('2026-11-06'), protocol_row('2026-11-05'),
             protocol_row('2026-11-04')],
            DEFINITION, '2026-11-05', '2026-11-06')
        self.assertEqual([row['date'] for row in rows], ['2026-11-05', '2026-11-06'])
        with self.assertRaises(IndexSourceError):
            normalize_index_bars([protocol_row(), protocol_row()], DEFINITION,
                                 '2026-11-06', '2026-11-06')
        with self.assertRaises(IndexSourceError):
            normalize_index_bars([protocol_row('2026-10-01')], DEFINITION,
                                 '2026-11-05', '2026-11-06')

    def test_rejects_invalid_values(self):
        for change in ({'close': 0}, {'high': 3600}, {'low': 3700},
                       {'vol': -1}, {'amount': -1}, {'close': float('nan')},
                       {'datetime': 'not-a-date'}):
            with self.subTest(change=change), self.assertRaises(IndexSourceError):
                normalize_index_bars([dict(protocol_row(), **change)], DEFINITION,
                                     '2026-11-06', '2026-11-06')


if __name__ == '__main__':
    unittest.main()
