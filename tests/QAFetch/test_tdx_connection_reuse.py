"""TDX 批量下载的连接复用与重试：避免每只证券新建连接触发限流。"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import unittest

# 按路径加载，避免导入 QUANTAXIS 包触发数据库初始化副作用
_MODULE_PATH = pathlib.Path(__file__).resolve().parents[2] / 'QUANTAXIS/QAFetch/tdx_daily.py'
_spec = importlib.util.spec_from_file_location('tdx_daily_under_test', _MODULE_PATH)
mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = mod
_spec.loader.exec_module(mod)


class FakeApi:
    """记录建连次数；可配置失败次数。"""

    def __init__(self, record=None, fail_times=0, fail_call_times=0):
        self.record = record
        self.fail_times = fail_times
        self.fail_call_times = fail_call_times
        self.connects = 0
        self.disconnects = 0
        self.ip = 'fake'
        self.port = 7709
        self.client = None

    def connect(self, ip, port, time_out=None):
        self.connects += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError('connect refused')
        return True

    def disconnect(self):
        self.disconnects += 1

    def get_security_bars(self, *args):
        # 一根落在窗口内的日线，避免被当成"无成交缺口"
        return [{'datetime': '2026-12-10 15:00', 'open': 10.0, 'high': 10.5,
                 'low': 9.9, 'close': 10.2, 'vol': 1000.0, 'amount': 1020000.0}]

    def get_xdxr_info(self, *args):
        if self.fail_call_times > 0:
            self.fail_call_times -= 1
            raise RuntimeError('calling function error')
        return []


def build_source(factory):
    recorded = []
    source = mod.TdxDailySource(record=lambda *a, **k: recorded.append((a, k)),
                                cancelled=lambda: False,
                                endpoints=[('fake', 7709)], api_factory=factory)
    return source, recorded


SECURITY = {'security_id': 'SH:600000', 'code': '600000', 'protocol_market': 1,
            'name': '甲', 'market': 'SH'}


class ConnectionReuseTests(unittest.TestCase):
    def test_reuses_one_connection_across_fetches(self):
        created = []

        def factory(record):
            api = FakeApi(record)
            created.append(api)
            return api

        source, _ = build_source(factory)
        for _ in range(5):
            source.fetch_period(SECURITY, '2026-12-01', '2026-12-10', 'day')
        self.assertEqual(len(created), 1, '5 次下载只应建连一次')
        self.assertEqual(created[0].connects, 1)
        source.close()
        self.assertEqual(created[0].disconnects, 1)

    def test_failed_connection_is_dropped_and_reconnected(self):
        created = []
        state = {'fail_first': 1}

        def factory(record):
            api = FakeApi(record, fail_times=state['fail_first'])
            state['fail_first'] = 0
            created.append(api)
            return api

        source, _ = build_source(factory)
        # 建连失败后应丢弃连接并重连成功（重试内完成），不能整只证券失败
        result = source.fetch_period(SECURITY, '2026-12-01', '2026-12-10', 'day')
        self.assertIsNotNone(result)
        self.assertGreaterEqual(len(created), 2, '失败连接应被丢弃并重新建连')


class RetryTests(unittest.TestCase):
    def test_transient_call_failure_is_retried(self):
        created = []
        state = {'fail_call_times': 1}

        def factory(record):
            api = FakeApi(record, fail_call_times=state['fail_call_times'])
            state['fail_call_times'] = 0  # 仅第一次调用失败，重试应成功
            created.append(api)
            return api

        source, recorded = build_source(factory)
        bars, actions, endpoint, coverage = source.fetch_period(
            SECURITY, '2026-12-01', '2026-12-10', 'day')
        self.assertEqual(len(bars), 1)
        self.assertEqual(coverage, 'full')
        # 出错连接会被丢弃，重试允许重新建连；关键是重试后能拿到数据
        self.assertGreaterEqual(len(created), 1)
        self.assertEqual(len(bars), 1)

    def test_retry_gives_up_after_limit(self):
        source, _ = build_source(lambda record: FakeApi(record, fail_call_times=99))
        with self.assertRaises(mod.SourceError):
            source.fetch_period(SECURITY, '2026-12-01', '2026-12-10', 'day')


if __name__ == '__main__':
    unittest.main()
