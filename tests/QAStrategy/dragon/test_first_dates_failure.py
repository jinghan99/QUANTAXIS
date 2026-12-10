"""上市日查询失败必须显式失败，不能静默跳过（否则上市天数过滤会用缺失当成无记录）。"""
from __future__ import annotations

import unittest

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from pymongo.errors import ExecutionTimeout

from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource, FirstDateQueryError
from QUANTAXIS.QAStrategy.dragon.contracts import DragonUnavailable, ScanRequest
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner
from tests.QAStrategy.dragon.test_end_to_end import _build


class FailingLookupCollection:
    """模拟 stock_day 查询超时。"""
    def find_one(self, query, projection=None, sort=None, max_time_ms=None):
        raise ExecutionTimeout('operation exceeded time limit', 50)


class FailingFirstDateDB(dict):
    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self[name]

    def __getitem__(self, name):
        if name == 'stock_day':
            return FailingLookupCollection()
        return dict.get(self, name)


class FirstDateFailureTests(unittest.TestCase):
    def test_lookup_failure_raises_instead_of_skipping(self):
        source = DragonInputSource(FailingFirstDateDB(), environment='dev')
        with self.assertRaises(FirstDateQueryError) as ctx:
            source.first_dates(['SH:600000'])
        self.assertIn('上市日查询失败', str(ctx.exception))

    def test_scan_maps_first_date_failure_to_unavailable(self):
        db, last = _build()
        source = DragonInputSource(db, environment='dev')

        def broken(_security_ids):
            raise FirstDateQueryError('stock_day 上市日查询失败（SH:600000）')

        source.first_dates = broken
        scanner = DragonScanner(source, None, DragonParameters(min_amount_ma20=0.0))
        with self.assertRaises(DragonUnavailable) as ctx:
            scanner.scan(ScanRequest(scope='all', as_of=last))
        self.assertIn('上市日查询失败', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
