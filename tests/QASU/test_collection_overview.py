"""采集数据总览的契约测试：禁止在请求路径逐周期计数（百万级集合会超时）。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

for _name, _rel in (("QUANTAXIS", "QUANTAXIS"),
                    ("QUANTAXIS.QASU", "QUANTAXIS/QASU")):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

repository_module = importlib.import_module('QUANTAXIS.QASU.collection_repository')


class FakeCollection:
    def __init__(self, name, documents=0, rows=None, distinct_values=None):
        self.name = name
        self._documents = documents
        self._rows = rows or {}
        self._distinct = distinct_values or []
        self.count_documents_calls = 0
        self.distinct_calls = 0

    def estimated_document_count(self):
        return self._documents

    def find_one(self, query=None, projection=None, sort=None, max_time_ms=None):
        return self._rows

    def count_documents(self, query, maxTimeMS=None):
        self.count_documents_calls += 1
        return self._documents

    def distinct(self, key, maxTimeMS=None):
        self.distinct_calls += 1
        return list(self._distinct)


class FakeDatabase:
    def __init__(self, collections):
        self._collections = collections
        self.stock_list = collections['stock_list']
        self.stock_day = collections['stock_day']
        self.stock_min = collections['stock_min']

    def list_collection_names(self):
        return list(self._collections)

    def __getitem__(self, name):
        return self._collections[name]


class DataOverviewTests(unittest.TestCase):
    def build(self):
        reference = {'market': 'SH', 'code': '600000'}
        collections = {
            'stock_list': FakeCollection('stock_list', documents=5582,
                                         rows=reference),
            'stock_day': FakeCollection('stock_day', documents=8_252_419,
                                        rows={'date': '2026-11-25'}),
            'stock_day_qfq': FakeCollection('stock_day_qfq', documents=21_452_623),
            'stock_min': FakeCollection('stock_min', documents=1_100_892,
                                        rows={'date': '2026-11-25',
                                              'datetime': '2026-11-25 15:00'},
                                        distinct_values=['30min', '15min', '60min']),
            'stock_week': FakeCollection('stock_week', documents=39_011,
                                         rows={'date': '2026-11-25'}),
            'index_day': FakeCollection('index_day', documents=1692,
                                        rows={'date': '2026-11-25'}),
        }
        return FakeDatabase(collections), collections

    def test_stock_min_exposes_period_types_without_counting(self):
        database, collections = self.build()
        overview = repository_module.CollectionRepository(database).data_overview()
        item = next(row for row in overview['items'] if row['collection'] == 'stock_min')
        self.assertEqual(item['period_types'], ['15min', '30min', '60min'])
        self.assertEqual(item['periods_source'], 'distinct_type')
        self.assertNotIn('periods', item)
        # 关键回归点：不能对 stock_min 逐周期计数。
        self.assertEqual(collections['stock_min'].count_documents_calls, 0)
        self.assertEqual(collections['stock_min'].distinct_calls, 1)

    def test_overview_keeps_status_semantics(self):
        database, _ = self.build()
        overview = repository_module.CollectionRepository(database).data_overview()
        self.assertEqual(overview['status'], 'available')
        by_name = {row['collection']: row for row in overview['items']}
        self.assertEqual(by_name['stock_min']['reference_security'], 'SH:600000')
        self.assertEqual(by_name['stock_min']['coverage_method'], 'reference_security_60min')
        # 未采集的集合必须显式标注，不得伪造为 available。
        self.assertEqual(by_name['stock_month']['status'], 'not_collected')
        self.assertIn('period_types', ' '.join(overview['notes']))


if __name__ == '__main__':
    unittest.main()
