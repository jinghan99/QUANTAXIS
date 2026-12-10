"""分钟线读取契约：只读 stock_min、升序返回、无数据明确不可用。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

# 只注册包骨架，避免执行 QUANTAXIS/__init__.py（会连接 MongoDB 并建索引）。
for _name, _rel in (('QUANTAXIS', 'QUANTAXIS'),
                    ('QUANTAXIS.QASU', 'QUANTAXIS/QASU'),
                    ('QUANTAXIS.QASU.desk', 'QUANTAXIS/QASU/desk')):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

repository = importlib.import_module('QUANTAXIS.QASU.desk.market_repository')


class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)
        self._limit = None

    def sort(self, key, direction):
        self._rows.sort(key=lambda row: row.get(key, ''), reverse=direction < 0)
        return self

    def limit(self, value):
        self._limit = value
        return self

    def __iter__(self):
        rows = self._rows if self._limit is None else self._rows[:self._limit]
        return iter(rows)


class _Collection:
    def __init__(self, rows):
        self.rows = list(rows)
        self.queries = []

    def find(self, criteria, projection=None, max_time_ms=None):
        self.queries.append(criteria)
        matched = [
            row for row in self.rows
            if all(row.get(key) == value for key, value in criteria.items()
                   if not isinstance(value, dict)) and (
                'date' not in criteria or
                criteria['date']['$gte'] <= row.get('date', '') <= criteria['date']['$lte'])
        ]
        return _Cursor(matched)


def minute_bar(datetime_text, close=10.0, vol=1000.0):
    return {'market': 'SH', 'code': '600000', 'security_id': 'SH:600000',
            'type': '60min', 'date': datetime_text[:10], 'datetime': datetime_text,
            'open': close, 'high': close, 'low': close, 'close': close,
            'vol': vol, 'amount': close * vol,
            'units': {'price': 'CNY', 'vol': 'shares', 'amount': 'CNY'}}


class MinuteBarsTests(unittest.TestCase):
    def build(self, rows):
        collection = _Collection(rows)
        database = types.SimpleNamespace(stock_min=collection)
        return repository.MarketRepository(database, environment='dev'), collection

    def test_returns_ascending_datetime_bars(self):
        rows = [minute_bar('2026-12-08 14:00', 11.0),
                minute_bar('2026-12-08 10:30', 10.0),
                minute_bar('2026-12-08 15:00', 12.0)]
        repo, collection = self.build(rows)
        payload = repo.minutes('SH:600000', '60min', '2026-12-01', '2026-12-08')
        self.assertEqual([bar['date'] for bar in payload['bars']],
                         ['2026-12-08 10:30', '2026-12-08 14:00', '2026-12-08 15:00'])
        self.assertEqual(payload['freq'], '60min')
        self.assertEqual(payload['adjustment'], 'raw')
        self.assertEqual(payload['units']['vol'], 'shares')
        self.assertEqual(payload['rows'], 3)
        self.assertFalse(payload['truncated'])
        self.assertEqual(collection.queries[0]['type'], '60min')

    def test_rejects_unknown_freq(self):
        repo, _ = self.build([minute_bar('2026-12-08 10:30')])
        for freq in ('day', '2min', ''):
            with self.assertRaises(repository.QueryError):
                repo.minutes('SH:600000', freq, '2026-12-01', '2026-12-08')

    def test_missing_data_is_unavailable_not_empty_table(self):
        repo, _ = self.build([])
        with self.assertRaises(repository.Unavailable):
            repo.minutes('SH:600000', '60min', '2026-12-01', '2026-12-08')

    def test_window_filter_and_truncation(self):
        rows = [minute_bar(f'2026-12-08 {hour:02d}:30') for hour in (10, 11, 14, 15)]
        rows.append(minute_bar('2026-11-01 10:30'))
        repo, collection = self.build(rows)
        repo.max_minute_bars = 3
        payload = repo.minutes('SH:600000', '60min', '2026-12-01', '2026-12-08')
        self.assertTrue(payload['truncated'])
        self.assertEqual(payload['limit'], 3)
        self.assertEqual(len(payload['bars']), 3)
        # 窗口下界必须下推到查询，避免把更早的数据读出来再丢弃。
        self.assertEqual(collection.queries[0]['date'], {'$gte': '2026-12-01', '$lte': '2026-12-08'})


if __name__ == '__main__':
    unittest.main()
