"""TDX 实时报价源：归一化、主机回退与不可用语义（不连外网）。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
for _name, _rel in (('QUANTAXIS', 'QUANTAXIS'),
                    ('QUANTAXIS.QAFetch', 'QUANTAXIS/QAFetch')):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

quote_source = importlib.import_module('QUANTAXIS.QAFetch.quote_source')


class FakeApi:
    def __init__(self, rows=None, connect_ok=True, error=None):
        self.rows = rows or []
        self.connect_ok = connect_ok
        self.error = error
        self.connected = None
        self.disconnects = 0

    def connect(self, host, port, time_out=4.0):
        if self.error:
            raise self.error
        self.connected = (host, port)
        return self.connect_ok

    def get_security_quotes(self, pairs):
        return [self.rows[(market, code)] for market, code in pairs if (market, code) in self.rows]

    def disconnect(self):
        self.disconnects += 1


def row(market, code, price=10.0, last_close=9.5):
    return {'market': market, 'code': code, 'price': price, 'last_close': last_close,
            'open': last_close, 'high': price, 'low': last_close,
            'vol': 1000, 'amount': 10000.0, 'bid1': price, 'ask1': price,
            'servertime': '10:00:01.000'}


class QuoteSourceTests(unittest.TestCase):
    def test_normalises_stock_and_index_rows(self):
        api = FakeApi(rows={(1, '600000'): row(1, '600000', 10.32, 10.27),
                            (1, '000001'): row(1, '000001', 3635.07, 3639.59)})
        source = quote_source.TdxQuoteSource(hosts=(('h1', 7709),), api_factory=lambda: api)
        result = source.fetch([('SH', '600000'), ('SH', '000001')])
        self.assertEqual([item['security_id'] for item in result], ['SH:600000', 'SH:000001'])
        self.assertAlmostEqual(result[0]['change_pct'], (10.32 / 10.27 - 1) * 100, places=4)
        self.assertEqual(result[0]['units']['volume'], 'lots')
        self.assertEqual(api.disconnects, 1)

    def test_falls_back_to_next_host(self):
        failing = FakeApi(connect_ok=False)
        working = FakeApi(rows={(0, '000001'): row(0, '000001')})
        apis = iter([failing, working])
        source = quote_source.TdxQuoteSource(
            hosts=(('h1', 7709), ('h2', 7709)), api_factory=lambda: next(apis))
        result = source.fetch([('SZ', '000001')])
        self.assertEqual(result[0]['security_id'], 'SZ:000001')
        self.assertEqual(working.connected, ('h2', 7709))

    def test_empty_payload_is_unavailable(self):
        source = quote_source.TdxQuoteSource(
            hosts=(('h1', 7709),), api_factory=lambda: FakeApi(rows={}))
        with self.assertRaises(quote_source.QuoteUnavailable):
            source.fetch([('SH', '600000')])

    def test_rejects_unknown_market_and_code(self):
        source = quote_source.TdxQuoteSource(hosts=(('h1', 7709),), api_factory=lambda: FakeApi())
        for pair in (('HK', '00700'), ('SH', '60000'), ('SH', 'abcdef')):
            with self.assertRaises(quote_source.QuoteUnavailable):
                source.fetch([pair])

    def test_batches_over_80_pairs(self):
        rows = {(1, f'{600000 + index}'): row(1, f'{600000 + index}')
                for index in range(90)}
        api = FakeApi(rows=rows)
        source = quote_source.TdxQuoteSource(hosts=(('h1', 7709),), api_factory=lambda: api)
        pairs = [('SH', f'{600000 + index}') for index in range(90)]
        self.assertEqual(len(source.fetch(pairs)), 90)


if __name__ == '__main__':
    unittest.main()
