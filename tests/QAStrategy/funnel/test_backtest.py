"""PIT-safe forward outcome tests; synthetic bars only."""
import unittest

from run._funnel_packages import component, load_funnel_packages

BACKTEST = component(load_funnel_packages(('QAStrategy',)), 'QAStrategy', 'backtest')

DAYS = ['2026-11-02', '2026-11-03', '2026-11-04', '2026-11-05', '2026-11-06', '2026-11-09']


class FakeSource:
    def __init__(self, bars=None, latest='2026-11-06'):
        self._bars = bars or {}
        self._latest = latest
        self.benchmark_data = {'2026-11-05': 100.0, '2026-11-06': 101.0}

    def latest_market_date(self):
        return self._latest

    def calendar(self, start, end):
        return [day for day in DAYS if start <= day <= end]

    def bars(self, security_id, start, end):
        return self._bars.get(security_id, {})

    def benchmark(self, start, end):
        return {day: value for day, value in self.benchmark_data.items()
                if start <= day <= end}


def run(created_at='2026-11-04T06:30:40+00:00', as_of='2026-11-03'):
    return {'run_id': 'r' * 32, 'parameters': {'as_of_date': as_of},
            'created_at': created_at, 'parameter_version': 'fixture_v1',
            'result': {'model_version': 'fixture_model'}}


def candidate(signal='buy', security_id='SH:600000', name='测试证券'):
    return {'security_id': security_id, 'name': name, 'signal': signal, 'sector': '银行',
            'details': {'industry': '银行业', 'cycle_sector': '银行',
                        'market_phase': 'recession'}}


class EntryRuleTests(unittest.TestCase):
    def test_entry_is_next_open_after_creation(self):
        # 14:30 CST on 11-04 -> next trading day open 11-05
        self.assertEqual(BACKTEST.entry_trading_day('2026-11-04T06:30:40+00:00', DAYS), '2026-11-05')
        # 08:00 CST on 11-04 -> same-day open
        self.assertEqual(BACKTEST.entry_trading_day('2026-11-04T00:00:00+00:00', DAYS), '2026-11-04')
        # missing creation time -> day after as-of
        self.assertEqual(BACKTEST.entry_trading_day(None, DAYS, as_of_date='2026-11-03'),
                         '2026-11-04')

    def test_horizon_exit_counts_trading_days_after_entry(self):
        self.assertEqual(BACKTEST.exit_trading_day('2026-11-05', 1, DAYS), '2026-11-06')
        self.assertEqual(BACKTEST.exit_trading_day('2026-11-05', 2, DAYS), '2026-11-09')

    def test_limit_ratio_by_board_and_st(self):
        self.assertAlmostEqual(BACKTEST.limit_ratio('SH:600000'), 0.10)
        self.assertAlmostEqual(BACKTEST.limit_ratio('SZ:300001'), 0.20)
        self.assertAlmostEqual(BACKTEST.limit_ratio('SH:688001'), 0.20)
        self.assertAlmostEqual(BACKTEST.limit_ratio('BJ:920000'), 0.30)
        self.assertAlmostEqual(BACKTEST.limit_ratio('SH:600000', '*ST测试'), 0.05)


class OutcomeTests(unittest.TestCase):
    def test_matured_trade_uses_t1_open_and_next_close(self):
        source = FakeSource({'SH:600000': {
            '2026-11-03': {'raw_close': 10.0},
            '2026-11-05': {'raw_open': 10.0, 'raw_close': 10.2, 'raw_vol': 100,
                           'qfq_open': 10.0, 'qfq_close': 10.2},
            '2026-11-06': {'raw_open': 10.3, 'raw_close': 11.0, 'raw_vol': 100,
                           'qfq_open': 10.3, 'qfq_close': 11.0},
        }})
        runner = BACKTEST.ForwardOutcomeRunner(source, horizons=(1, 2), cost_bps=15)
        rows = runner.evaluate_run(run(), [candidate()])
        by_horizon = {row['horizon']: row for row in rows}
        self.assertEqual(by_horizon[1]['status'], 'matured')
        self.assertEqual(by_horizon[1]['entry_date'], '2026-11-05')
        self.assertEqual(by_horizon[1]['exit_date'], '2026-11-06')
        self.assertAlmostEqual(by_horizon[1]['return_net'], 0.1 - 0.0015, places=6)
        self.assertEqual(by_horizon[2]['status'], 'pending')

    def test_limit_up_entry_is_not_traded(self):
        source = FakeSource({'SH:600000': {
            '2026-11-03': {'raw_close': 10.0},
            '2026-11-05': {'raw_open': 11.0, 'raw_close': 11.0, 'raw_vol': 100,
                           'qfq_open': 11.0, 'qfq_close': 11.0},
        }})
        runner = BACKTEST.ForwardOutcomeRunner(source, horizons=(1,))
        rows = runner.evaluate_run(run(), [candidate()])
        self.assertEqual(rows[0]['status'], 'limit_up_entry')

    def test_strict_pit_gate_rejects_unready_run(self):
        source = FakeSource({})
        runner = BACKTEST.ForwardOutcomeRunner(
            source, horizons=(1,), require_pit=True,
            pit_audit=lambda _run: {'ready': False, 'blocking_reasons': ['missing flow']})
        with self.assertRaises(BACKTEST.PitGateFailed) as context:
            runner.evaluate_run(run(), [candidate()])
        self.assertIn('missing flow', str(context.exception))

    def test_strict_pit_tags_matured_rows(self):
        source = FakeSource({'SH:600000': {
            '2026-11-03': {'raw_close': 10.0},
            '2026-11-05': {'raw_open': 10.0, 'raw_close': 10.2, 'raw_vol': 100,
                           'qfq_open': 10.0, 'qfq_close': 10.2},
            '2026-11-06': {'raw_open': 10.3, 'raw_close': 11.0, 'raw_vol': 100,
                           'qfq_open': 10.3, 'qfq_close': 11.0},
        }})
        runner = BACKTEST.ForwardOutcomeRunner(
            source, horizons=(1,), require_pit=True,
            pit_audit=lambda _run: {'ready': True})
        rows = runner.evaluate_run(run(), [candidate()])
        self.assertEqual(rows[0]['data_mode'], 'pit')
        self.assertTrue(rows[0]['pit_ready'])

    def test_summary_reports_win_rate_and_pending(self):
        rows = [
            {'signal': 'buy', 'horizon': 1, 'status': 'matured', 'return_net': 0.02,
             'excess_return': 0.01},
            {'signal': 'buy', 'horizon': 1, 'status': 'matured', 'return_net': -0.01,
             'excess_return': -0.02},
            {'signal': 'buy', 'horizon': 1, 'status': 'pending'},
        ]
        result = BACKTEST.summarize(rows)
        group = result['groups'][0]
        self.assertEqual(group['n'], 2)
        self.assertEqual(group['wins'], 1)
        self.assertEqual(group['win_rate'], 0.5)
        self.assertEqual(group['excess_win_rate'], 0.5)
        self.assertEqual(result['pending'], {'pending': 1})


if __name__ == '__main__':
    unittest.main()
