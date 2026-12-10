"""盘中关注池调度门控：交易日历决定是否排队，日历缺失时显式 unavailable。

模块按路径加载，避免导入 QUANTAXIS 包时的数据库索引副作用（同 tests/test_daily_schedule.py）。
"""
import importlib.util
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

MODULE_PATH = Path(__file__).resolve().parents[2] / 'QUANTAXIS/QASU/daily_schedule.py'
SHANGHAI = ZoneInfo('Asia/Shanghai')


def load_module():
    for name in ('QUANTAXIS', 'QUANTAXIS.QASU', 'QUANTAXIS.QASU.collection_repository'):
        sys.modules.setdefault(name, types.ModuleType(name))
    repo = sys.modules['QUANTAXIS.QASU.collection_repository']
    if not hasattr(repo, 'TaskConflict'):
        repo.TaskConflict = type('TaskConflict', (Exception,), {})
    spec = importlib.util.spec_from_file_location('daily_schedule_under_test', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 14, 10, 0, tzinfo=SHANGHAI)  # 周一 10:00，交易时段内


class FakeManager:
    environment = 'dev'

    def __init__(self):
        self.payloads = []

    def submit(self, payload):
        self.payloads.append(payload)
        return {'task_id': 'task-1'}


class FakePool:
    database = object()
    limit = 50

    def resolve(self):
        return {'securities': ['SH:600000'], 'counts': {}, 'errors': [], 'truncated': False}


class IntradayCalendarGateTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()
        self.manager = FakeManager()
        self.module._MANAGER = self.manager
        self.module._INTRADAY_POOL = FakePool()
        patcher = mock.patch.object(self.module, 'datetime', FixedDatetime)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_non_trading_day_is_skipped_without_submit(self):
        with mock.patch.object(self.module, '_calendar_trading_day', return_value=False):
            result = self.module.submit_intraday_pool_collection()
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['reason'], 'non-trading day')
        self.assertEqual(self.manager.payloads, [])

    def test_calendar_not_covering_date_is_unavailable_not_queued(self):
        with mock.patch.object(self.module, '_calendar_trading_day', return_value=None):
            result = self.module.submit_intraday_pool_collection()
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['reason'], 'trading calendar does not cover date')
        self.assertEqual(self.manager.payloads, [])

    def test_trading_day_queues_bounded_5min_task(self):
        with mock.patch.object(self.module, '_calendar_trading_day', return_value=True):
            result = self.module.submit_intraday_pool_collection()
        self.assertEqual(result['status'], 'queued')
        self.assertEqual(len(self.manager.payloads), 1)
        payload = self.manager.payloads[0]
        self.assertEqual(payload['period'], '5min')
        self.assertEqual(payload['scope'], 'specified')
        self.assertEqual(payload['securities'], ['SH:600000'])

    def test_force_bypasses_calendar_gate(self):
        with mock.patch.object(self.module, '_calendar_trading_day', return_value=False) as gate:
            result = self.module.submit_intraday_pool_collection(force=True)
        gate.assert_not_called()
        self.assertEqual(result['status'], 'queued')


if __name__ == '__main__':
    unittest.main()
