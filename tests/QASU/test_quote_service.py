"""实时报价：短 TTL 缓存、有界批量、指数映射与不可用语义。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[2]
for _name, _rel in (('QUANTAXIS', 'QUANTAXIS'),
                    ('QUANTAXIS.QAFetch', 'QUANTAXIS/QAFetch'),
                    ('QUANTAXIS.QASU', 'QUANTAXIS/QASU'),
                    ('QUANTAXIS.QASU.desk', 'QUANTAXIS/QASU/desk')):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

quote_source = importlib.import_module('QUANTAXIS.QAFetch.quote_source')
service_module = importlib.import_module('QUANTAXIS.QASU.desk.quote_service')
SHANGHAI = ZoneInfo('Asia/Shanghai')


def item(security_id, price=10.0, last_close=9.5):
    market, code = security_id.split(':')
    return {'security_id': security_id, 'market': market, 'code': code,
            'price': price, 'last_close': last_close,
            'open': last_close, 'high': price, 'low': last_close,
            'change_pct': (price / last_close - 1) * 100,
            'volume': 1000.0, 'amount': 10000.0, 'bid1': price, 'ask1': price,
            'time': '09:31:00', 'source': 'TDX',
            'units': {'price': 'CNY', 'volume': 'lots', 'amount': 'CNY'}}


class FakeSource:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def fetch(self, securities):
        self.calls.append(list(securities))
        if self.error:
            raise self.error
        return [item(f'{market}:{code}') for market, code in securities]


class QuoteServiceTests(unittest.TestCase):
    def build(self, source=None, **kwargs):
        return service_module.QuoteService(source or FakeSource(), **kwargs)

    def test_dedupes_and_maps_indices(self):
        source = FakeSource()
        service = self.build(source)
        payload = service.get(['SH:600000', 'sh:600000'], ['sh', 'cyb'])
        self.assertEqual([row['security_id'] for row in payload['items']],
                         ['SH:600000', 'SH:000001', 'SZ:399006'])
        self.assertEqual(payload['items'][1]['name'], '上证指数')
        self.assertEqual(payload['items'][1]['kind'], 'index')
        self.assertEqual(payload['items'][0]['kind'], 'stock')
        self.assertEqual(source.calls, [[('SH', '600000'), ('SH', '000001'), ('SZ', '399006')]])

    def test_second_call_hits_cache(self):
        source = FakeSource()
        service = self.build(source)
        service.get(['SH:600000'])
        second = service.get(['SH:600000'])
        self.assertEqual(second['cache'], 'hit')
        self.assertEqual(len(source.calls), 1)

    def test_cache_expires_after_ttl(self):
        source = FakeSource()
        now = [1000.0]
        service = self.build(source, ttl=3.0, clock=lambda: now[0])
        service.get(['SH:600000'])
        now[0] += 5
        payload = service.get(['SH:600000'])
        self.assertEqual(payload['cache'], 'miss')
        self.assertEqual(len(source.calls), 2)

    def test_rejects_bad_input_and_oversize(self):
        service = self.build()
        with self.assertRaises(ValueError):
            service.get(['600000'])
        with self.assertRaises(ValueError):
            service.get([], ['nope'])
        with self.assertRaises(ValueError):
            service.get([])
        with self.assertRaises(ValueError):
            service.get([f'SH:{600000 + index}' for index in range(51)])

    def test_source_failure_propagates(self):
        service = self.build(FakeSource(error=quote_source.QuoteUnavailable('down')))
        with self.assertRaises(quote_source.QuoteUnavailable):
            service.get(['SH:600000'])

    def test_session_state(self):
        state = service_module.QuoteService.session_state
        self.assertEqual(state(datetime(2026, 12, 9, 10, 0, tzinfo=SHANGHAI)), 'open')
        self.assertEqual(state(datetime(2026, 12, 9, 12, 0, tzinfo=SHANGHAI)), 'closed')
        self.assertEqual(state(datetime(2026, 12, 9, 14, 30, tzinfo=SHANGHAI)), 'open')
        self.assertEqual(state(datetime(2026, 12, 12, 10, 0, tzinfo=SHANGHAI)), 'closed')


if __name__ == '__main__':
    unittest.main()
