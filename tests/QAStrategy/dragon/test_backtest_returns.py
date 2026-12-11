"""龙头策略回测的收益/费用/断点纯函数：不触库。"""
import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest

MODULE_PATH = pathlib.Path(__file__).resolve().parents[3] / 'run/backtest_dragon.py'
spec = importlib.util.spec_from_file_location('backtest_dragon_under_test', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module  # dataclasses 需要模块已注册
spec.loader.exec_module(module)


class RoundTripTests(unittest.TestCase):
    def test_flat_price_loses_fees_and_slippage(self):
        ret = module.round_trip_return(10.0, 10.0, module.Fees())
        self.assertLess(ret, 0)
        self.assertGreater(ret, -0.01)

    def test_price_gain_must_exceed_costs(self):
        fees = module.Fees()
        small = module.round_trip_return(10.0, 10.05, fees)
        big = module.round_trip_return(10.0, 11.0, fees)
        self.assertGreater(big, small)
        self.assertGreater(big, 0.09)

    def test_invalid_price_raises(self):
        with self.assertRaises(ValueError):
            module.round_trip_return(0, 10.0, module.Fees())
        with self.assertRaises(ValueError):
            module.round_trip_return(10.0, None, module.Fees())


class SummaryTests(unittest.TestCase):
    def test_summarize_reports_win_rate_and_quantiles(self):
        summary = module.summarize([0.1, -0.05, 0.02, -0.01, 0.2])
        self.assertEqual(summary['n'], 5)
        self.assertAlmostEqual(summary['win_rate'], 3 / 5)
        self.assertAlmostEqual(summary['median'], 0.02)
        self.assertLessEqual(summary['p10'], summary['p90'])

    def test_summarize_empty(self):
        self.assertEqual(module.summarize([]), {'n': 0})

    def test_compound_and_drawdown(self):
        values = [0.1, -0.1, 0.05]
        self.assertAlmostEqual(module.compound(values), 1.1 * 0.9 * 1.05 - 1)
        self.assertAlmostEqual(module.max_drawdown(values), -0.1)

    def test_compound_empty_is_zero(self):
        self.assertEqual(module.compound([]), 0)
        self.assertEqual(module.max_drawdown([]), 0)


class CheckpointTests(unittest.TestCase):
    """断点文件必须可原子写入、可读回，损坏时不崩溃。"""

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'ckpt.json'
            book = {'2026-12-10': [{'security_id': 'SH:600000', 'rank': 1}]}
            skipped = [{'as_of': '2026-12-09', 'reason': 'no boards'}]
            module.save_checkpoint(path, book, skipped)
            loaded = module.load_checkpoint(path)
            self.assertEqual(loaded['book'], book)
            self.assertEqual(loaded['skipped'], skipped)

    def test_missing_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = module.load_checkpoint(pathlib.Path(tmp) / 'none.json')
            self.assertEqual(loaded, {'book': {}, 'skipped': []})

    def test_corrupt_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'ckpt.json'
            path.write_text('{not json', encoding='utf-8')
            self.assertEqual(module.load_checkpoint(path), {'book': {}, 'skipped': []})

    def test_resume_skips_completed_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'ckpt.json'
            module.save_checkpoint(
                path, {'2026-12-10': [{'security_id': 'SH:600000'}]}, [])
            calls = []

            class FakeScanner:
                def scan(self, request):
                    calls.append(request.as_of)
                    return {'candidates': [{'security_id': 'SZ:000001', 'rank': 1}]}

            book, skipped = module.build_candidate_book(
                object(), ['2026-12-10', '2026-12-09'], 'dev',
                scanner=FakeScanner(), checkpoint=path, resume=True,
                request_factory=lambda as_of: types.SimpleNamespace(as_of=as_of))
            self.assertEqual(calls, ['2026-12-09'])
            self.assertEqual(sorted(book), ['2026-12-09', '2026-12-10'])
            self.assertEqual(skipped, [])


class PreflightTests(unittest.TestCase):
    """回测前门禁：采集在跑或负载过高时必须拒绝。"""

    class FakeTasks:
        def __init__(self, rows):
            self.rows = rows

        def find(self, query, projection=None, **kwargs):
            return self

        def limit(self, value):
            return self.rows[:value]

    class FakeDB(dict):
        def __init__(self, rows):
            super().__init__()
            dict.__setitem__(self, 'market_data_tasks', PreflightTests.FakeTasks(rows))

        def __getattr__(self, name):
            if name.startswith('_'):
                raise AttributeError(name)
            return self[name]

    def test_blocks_when_collection_running(self):
        db = self.FakeDB([{'task_id': 'abc12345', 'status': 'running'}])
        gate = module.preflight(db, load_getter=lambda: 0.1)
        self.assertFalse(gate['ok'])
        self.assertIn('采集任务', gate['reasons'][0])

    def test_blocks_when_load_too_high(self):
        db = self.FakeDB([])
        gate = module.preflight(db, max_load_per_core=1.0, load_getter=lambda: 99.0)
        self.assertFalse(gate['ok'])
        self.assertIn('负载', gate['reasons'][0])

    def test_small_queued_tasks_do_not_block(self):
        db = self.FakeDB([{'task_id': 'tiny0001', 'status': 'queued',
                           'parameters': {'securities': ['SH:600000'] * 5, 'scope': 'specified'}}])
        gate = module.preflight(db, load_getter=lambda: 0.0)
        self.assertTrue(gate['ok'])

    def test_large_queued_task_blocks(self):
        db = self.FakeDB([{'task_id': 'big00001', 'status': 'queued',
                           'parameters': {'securities': ['SH:600000'] * 500, 'scope': 'specified'}}])
        gate = module.preflight(db, load_getter=lambda: 0.0)
        self.assertFalse(gate['ok'])

    def test_passes_when_idle(self):
        db = self.FakeDB([])
        gate = module.preflight(db, load_getter=lambda: 0.0)
        self.assertTrue(gate['ok'])
        self.assertEqual(gate['reasons'], [])


if __name__ == '__main__':
    unittest.main()
