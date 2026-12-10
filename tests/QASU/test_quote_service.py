"""实时报价：短 TTL 缓存、有界批量、指数映射与不可用语义。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest
import unittest.mock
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


class FixedDatetime(datetime):
    moment = datetime(2026, 12, 14, 10, 0, tzinfo=SHANGHAI)

    @classmethod
    def now(cls, tz=None):
        return cls.moment


class QuoteStatusTests(unittest.TestCase):
    def setUp(self):
        patcher = unittest.mock.patch.object(service_module, 'datetime', FixedDatetime)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, rows, **kwargs):
        class Source:
            def fetch(self_inner, securities):
                return rows(securities)
        return service_module.QuoteService(Source(), **kwargs)

    def test_open_session_complete_is_available(self):
        service = self.build(lambda securities: [item(f'{m}:{c}') for m, c in securities])
        payload = service.get(['SH:600000'])
        self.assertEqual(payload['status'], 'available')
        self.assertFalse(payload['delayed'])
        self.assertIsNone(payload['reason'])
        self.assertEqual(payload['not_returned'], [])
        self.assertEqual(payload['no_trade'], [])

    def test_missing_quote_is_partial_and_named(self):
        service = self.build(lambda securities: [item('SH:600000')])
        payload = service.get(['SH:600000', 'SZ:000001', 'SH:600519'])
        self.assertEqual(payload['status'], 'partial')
        self.assertEqual(payload['not_returned'], ['SZ:000001', 'SH:600519'])
        self.assertEqual([row['security_id'] for row in payload['items']], ['SH:600000'])
        self.assertIn('2 只证券未返回报价', payload['reason'])

    def test_zero_price_is_no_trade_not_minus_100_percent(self):
        service = self.build(lambda securities: [item('SH:600000', price=0.0, last_close=10.0)])
        payload = service.get(['SH:600000'])
        row = payload['items'][0]
        self.assertIsNone(row['price'])
        self.assertIsNone(row['change_pct'])
        self.assertTrue(row['no_trade'])
        self.assertEqual(payload['no_trade'], ['SH:600000'])
        self.assertEqual(payload['status'], 'partial')

    def test_closed_session_is_degraded_snapshot_not_realtime(self):
        FixedDatetime.moment = datetime(2026, 12, 14, 21, 0, tzinfo=SHANGHAI)
        self.addCleanup(setattr, FixedDatetime, 'moment', datetime(2026, 12, 14, 10, 0, tzinfo=SHANGHAI))
        service = self.build(lambda securities: [item(f'{m}:{c}') for m, c in securities])
        payload = service.get(['SH:600000'])
        self.assertEqual(payload['session'], 'closed')
        self.assertEqual(payload['status'], 'degraded')
        self.assertTrue(payload['delayed'])
        self.assertIn('最近成交快照', payload['reason'])

    def test_cached_items_are_copies_not_shared_state(self):
        service = self.build(lambda securities: [item(f'{m}:{c}') for m, c in securities])
        first = service.get(['SH:600000'])
        first['items'][0]['name'] = 'tampered'
        second = service.get(['SH:600000'])
        self.assertNotEqual(second['items'][0].get('name'), 'tampered')

    def test_cache_evicts_oldest_entries_beyond_limit(self):
        service = self.build(lambda securities: [item(f'{m}:{c}') for m, c in securities])
        ticks = iter(range(1, 10000))
        service._clock = lambda: float(next(ticks))
        for index in range(service_module.MAX_CACHE + 5):
            service._store([item(f'SZ:{index:06d}')])
        self.assertLessEqual(len(service._cache), service_module.MAX_CACHE)
        self.assertNotIn('SZ:000000', service._cache)
        self.assertIn(f'SZ:{service_module.MAX_CACHE + 4:06d}', service._cache)
