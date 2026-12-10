"""盘中关注池契约：持仓 ∪ 自选 ∪ 漏斗，合并去重、有界、来源失败不伪造。"""
from __future__ import annotations

import importlib
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

for _name, _rel in (('QUANTAXIS', 'QUANTAXIS'),
                    ('QUANTAXIS.QASU', 'QUANTAXIS/QASU'),
                    ('QUANTAXIS.QASU.desk', 'QUANTAXIS/QASU/desk')):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

pool_module = importlib.import_module('QUANTAXIS.QASU.desk.intraday_pool')


def build(limit=50):
    return pool_module.IntradayPool(database=object(), limit=limit, environment='dev')


class MergeTests(unittest.TestCase):
    def resolve(self, holdings, watchlist, funnel, limit=50):
        pool = build(limit)
        pool._holdings = lambda: holdings
        pool._watchlist = lambda: watchlist
        pool._funnel = lambda: funnel
        return pool.resolve()

    def test_priority_order_and_dedupe(self):
        result = self.resolve(['SH:600000', 'SZ:000001'], ['SZ:000001', 'SH:600519'],
                              ['SH:600519', 'SZ:300750'])
        self.assertEqual(result['securities'],
                         ['SH:600000', 'SZ:000001', 'SH:600519', 'SZ:300750'])
        self.assertEqual([item['source'] for item in result['items']],
                         ['holdings', 'holdings', 'watchlist', 'funnel'])
        self.assertEqual(result['counts']['merged'], 4)

    def test_limit_truncates_and_reports(self):
        result = self.resolve([f'SH:{600000 + index}' for index in range(10)],
                              ['SZ:000001'], [], limit=5)
        self.assertEqual(len(result['securities']), 5)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['counts']['merged'], 11)
        self.assertEqual(result['counts']['selected'], 5)

    def test_invalid_identities_are_dropped(self):
        result = self.resolve(['600000', 'SH:600000', 'SH:60000'], [], [])
        self.assertEqual(result['securities'], ['SH:600000'])

    def test_source_failure_is_reported_not_faked(self):
        pool = build()
        pool._holdings = lambda: ['SH:600000']
        pool._watchlist = lambda: (_ for _ in ()).throw(RuntimeError('watchlist down'))
        pool._funnel = lambda: []
        result = pool.resolve()
        self.assertEqual(result['securities'], ['SH:600000'])
        self.assertEqual(len(result['errors']), 1)
        self.assertIn('watchlist', result['errors'][0])
        self.assertIn('RuntimeError', result['errors'][0])


class _Cursor(list):
    def sort(self, *args, **kwargs):
        return self

    def limit(self, value):
        return _Cursor(self[:value])


class _Collection:
    def __init__(self, rows):
        self.rows = rows

    def find(self, *args, **kwargs):
        return _Cursor(self.rows)

    def find_one(self, *args, **kwargs):
        return self.rows[0] if self.rows else None


class ReadSourceTests(unittest.TestCase):
    def test_watchlist_and_funnel_parse_documents(self):
        pool = build()
        pool.database = types.SimpleNamespace(
            chan_watchlist=_Collection([{'security_id': 'SH:600000'},
                                        {'security_id': 'bad'}]),
            funnel_scan_runs=_Collection([{'_id': 'run-1'}]),
            funnel_scan_candidates=_Collection([
                {'security_id': 'SZ:300750', 'signal': 'buy'},
                {'security_id': 'SH:600519', 'signal': 'watch'}]))
        self.assertEqual(pool._watchlist(), ['SH:600000'])
        self.assertEqual(pool._funnel(), ['SZ:300750', 'SH:600519'])

    def test_no_completed_funnel_run_yields_empty(self):
        pool = build()
        pool.database = types.SimpleNamespace(
            funnel_scan_runs=_Collection([]),
            funnel_scan_candidates=_Collection([{'security_id': 'SZ:300750'}]))
        self.assertEqual(pool._funnel(), [])


if __name__ == '__main__':
    unittest.main()
