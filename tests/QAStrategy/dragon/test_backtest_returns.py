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
            self.assertEqual(loaded, {'book': {}, 'skipped': [], 'regimes': {}})

    def test_corrupt_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'ckpt.json'
            path.write_text('{not json', encoding='utf-8')
            self.assertEqual(module.load_checkpoint(path),
                             {'book': {}, 'skipped': [], 'regimes': {}})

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

            book, skipped, regimes = module.build_candidate_book(
                object(), ['2026-12-10', '2026-12-09'], 'dev',
                scanner=FakeScanner(), checkpoint=path, resume=True,
                request_factory=lambda as_of: types.SimpleNamespace(as_of=as_of))
            self.assertEqual(calls, ['2026-12-09'])
            self.assertEqual(sorted(book), ['2026-12-09', '2026-12-10'])
            self.assertEqual(skipped, [])
            self.assertEqual(regimes, {})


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


class BookRuleSimulationTests(unittest.TestCase):
    """书规则逐日模拟：止损、顶部硬信号、涨停开盘不买、跌停顺延、不可交易跳过。"""

    DAYS = [f'2026-01-{d:02d}' for d in range(1, 21)]

    def _bar(self, date, open_, close, prev_close=None):
        return types.SimpleNamespace(date=date, open=open_, high=max(open_, close) * 1.01,
                                     low=min(open_, close) * 0.99, close=close, amount=1e8)

    def _series(self, closes, opens=None):
        opens = opens or closes
        return [self._bar(day, opens[i], closes[i]) for i, day in enumerate(self.DAYS[:len(closes)])]

    def _run(self, qfq, raw=None, *, tradable=True, tops_fn=None, horizon=5, stop=0.08,
             scale=1.0):
        sid = 'SH:600000'
        book = {self.DAYS[0]: [{'security_id': sid, 'rank': 1, 'role': '龙一',
                                'tradable': tradable, 'position_scale': scale}]}
        raw = raw if raw is not None else qfq
        return module.simulate_book_rules(
            book, {sid: qfq}, {sid: raw}, self.DAYS, [horizon], module.Fees(),
            ratios={sid: 0.10}, stop_loss_pct=stop,
            tops_fn=tops_fn or (lambda bars, **kw: {'hard_signals': []}))

    def test_holds_to_horizon_when_nothing_triggers(self):
        flat = self._series([10.0] * 20)
        trades = self._run(flat, horizon=5)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]['status'], 'filled')
        self.assertEqual(trades[0]['reason'], '持有期满')
        self.assertEqual(trades[0]['hold_days'], 5)

    def test_stop_loss_exits_next_open(self):
        closes = [10.0, 10.0, 8.9] + [8.9] * 17   # 信号次日买入后第 2 天收盘 -11%
        trades = self._run(self._series(closes), horizon=5)
        self.assertEqual(trades[0]['reason'], '止损')
        self.assertLess(trades[0]['hold_days'], 5)

    def test_top_hard_signal_exits_next_open(self):
        calls = {'n': 0}

        def tops(bars, **kwargs):
            calls['n'] += 1
            return {'hard_signals': ['T5_bearish_engulf'] if len(bars) >= 3 else []}

        trades = self._run(self._series([10.0] * 20), tops_fn=tops, horizon=5)
        self.assertEqual(trades[0]['reason'], '顶部硬信号')
        self.assertGreater(calls['n'], 0)

    def test_limit_up_open_cannot_be_bought(self):
        qfq = self._series([10.0] * 20)
        raw = self._series([10.0] * 20)
        # 信号日收盘 10.0；次日原始开盘 11.0 = 涨停价，买不进
        raw[1] = self._bar(self.DAYS[1], 11.0, 11.0)
        trades = self._run(qfq, raw, horizon=5)
        self.assertEqual(trades[0]['status'], 'skipped')
        self.assertIn('涨停', trades[0]['reason'])

    def test_limit_down_open_delays_exit(self):
        qfq = self._series([10.0] * 20)
        raw = self._series([10.0] * 20)
        # 持有期满那天（entry+5 的开盘）跌停：顺延一天卖出
        exit_day_index = 1 + 5
        prev = raw[exit_day_index - 1]
        raw[exit_day_index] = self._bar(self.DAYS[exit_day_index], 9.0, 9.0)
        trades = self._run(qfq, raw, horizon=5)
        self.assertEqual(trades[0]['status'], 'filled')
        self.assertEqual(trades[0]['hold_days'], 6)

    def test_non_tradable_candidate_is_not_traded(self):
        trades = self._run(self._series([10.0] * 20), tradable=False, horizon=5)
        self.assertEqual(trades, [])

    def test_summary_counts_exit_reasons(self):
        trades = [
            {'status': 'filled', 'ret': 0.02, 'horizon_max': 5, 'reason': '止损', 'hold_days': 2},
            {'status': 'filled', 'ret': -0.01, 'horizon_max': 5, 'reason': '持有期满', 'hold_days': 5},
            {'status': 'skipped', 'reason': '涨停开盘买不进'},
        ]
        summary = module.summarize_book_trades(trades, 5)
        self.assertEqual(summary['filled']['n'], 2)
        self.assertEqual(summary['skipped'], 1)
        self.assertEqual(summary['exit_reasons'], {'止损': 1, '持有期满': 1})
        self.assertEqual(summary['skipped_reasons'], {'涨停开盘买不进': 1})


    def test_limit_down_delay_past_data_end_is_skipped(self):
        qfq = self._series([10.0] * 8)
        raw = self._series([10.0] * 8)
        # 到期日 6 与次日 7 均跌停：顺延后仍无卖出行情，应记 skipped，不能越界
        raw[6] = self._bar(self.DAYS[6], 9.0, 9.0)
        raw[7] = self._bar(self.DAYS[7], 8.1, 8.1)
        trades = self._run(qfq, raw, horizon=5)
        self.assertEqual(trades[0]['status'], 'skipped')
        self.assertEqual(trades[0]['reason'], '无卖出行情')


    def test_position_scale_applies_to_weighted_return(self):
        flat = self._series([10.0] * 20)
        trades = self._run(flat, horizon=5, scale=0.3)
        self.assertAlmostEqual(trades[0]['position_scale'], 0.3)
        self.assertAlmostEqual(trades[0]['ret_weighted'], trades[0]['ret'] * 0.3)
        summary = module.summarize_book_trades(trades, 5)
        self.assertAlmostEqual(summary['mean_position_scale'], 0.3)
        self.assertAlmostEqual(summary['weighted']['mean'],
                               summary['filled']['mean'] * 0.3)


class CachedSourceTests(unittest.TestCase):
    def test_amount_history_aggregates_once_and_slices_by_as_of(self):
        calls = {'n': 0}

        class Col:
            def aggregate(self, pipeline, maxTimeMS=None):
                calls['n'] += 1
                return [{'_id': f'2026-01-{d:02d}', 'amount': float(d)} for d in range(1, 31)]

        class DB:
            stock_day = Col()

        class Src:
            db = DB()

            def amount_history(self, as_of, days=250):
                raise AssertionError('不应逐日聚合')

        cached = module.CachingDragonSource(Src(), bar_start='2026-01-01',
                                            bar_end='2026-01-31', timeout_ms=1000)
        # 至少取 20 日：as_of 之前的日期参与分位，之后的日期不得泄漏
        self.assertEqual(cached.amount_history('2026-01-10', days=20),
                         [float(d) for d in range(1, 11)])
        self.assertEqual(cached.amount_history('2026-01-25', days=20),
                         [float(d) for d in range(6, 26)])
        self.assertEqual(calls['n'], 1)

    def test_amount_history_failure_returns_empty_without_fake_values(self):
        class Col:
            def aggregate(self, pipeline, maxTimeMS=None):
                raise RuntimeError('MaxTimeMSExpired')

        class DB:
            stock_day = Col()

        class Src:
            db = DB()

        cached = module.CachingDragonSource(Src(), bar_start='2026-01-01',
                                            bar_end='2026-01-31', timeout_ms=1000)
        self.assertEqual(cached.amount_history('2026-01-05'), [])

    def test_summarize_regimes_counts_states(self):
        regimes = {f'2026-01-{d:02d}': {'state': 'defense' if d < 4 else 'offense'}
                   for d in range(1, 7)}
        out = module.summarize_regimes(regimes)
        self.assertEqual(out['states'], {'defense': 3, 'offense': 3})
        self.assertEqual(out['days'], 6)
        self.assertEqual(out['first_days']['offense'],
                         ['2026-01-04', '2026-01-05', '2026-01-06'])


if __name__ == '__main__':
    unittest.main()
