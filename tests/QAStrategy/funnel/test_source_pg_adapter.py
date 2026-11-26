"""Contract tests for the source-PG -> funnel adapter; synthetic fixtures only."""
from datetime import date, datetime, time
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import unittest

import pandas as pd

from run._funnel_packages import component, load_funnel_packages
from tests.QAStrategy.funnel.support import PACKAGES, PARAMETERS, FunnelScanner, InputUnavailable

ADAPTER = component(PACKAGES, 'QAStrategy', 'source_pg_adapter')
CONTRACTS = component(PACKAGES, 'QAStrategy', 'contracts')
INDICATORS = component(PACKAGES, 'QAIndicator', 'indicators')

TZ = ZoneInfo('Asia/Shanghai')
AS_OF = date(2026, 10, 30)
DATES = tuple(d.date() for d in pd.bdate_range(end=str(AS_OF), periods=200))
BOARDS = ('银行', '半导体概念', '新能源车链')


def bar(day, security_id, close=10.0):
    return {'security_id': security_id, 'code': security_id.split(':')[1],
            'exchange': security_id.split(':')[0], 'date': day,
            'open': close - 0.05, 'high': close + 0.1, 'low': close - 0.1,
            'close': close, 'vol': 1_000_000.0, 'amount': 500_000_000.0}


class FakeReader:
    def __init__(self, count=60):
        self.count = count
        self.items = [
            {'security_id': f'SZ:{i:06d}', 'code': f'{i:06d}', 'exchange': 'SZ',
             'amount': 500_000_000.0 + i} for i in range(count)
        ]

    def preflight(self, as_of):
        return {'status': 'ready', 'ready': True, 'as_of_date': as_of.isoformat(),
                'components': [], 'blocking_reasons': []}

    def latest_membership_date(self, as_of):
        return AS_OF

    def universe(self, as_of, limit=200, extra_securities=()):
        return self.items[:limit]

    def bars(self, base_table, security_id, as_of, limit=260):
        values = [10.0 + i * 0.01 + ((i % 7) - 3) * 0.03 for i in range(len(DATES))]
        rows = [bar(day, security_id, values[i]) for i, day in enumerate(DATES)]
        return rows[-limit:] if base_table.endswith('qfq') else rows[-10:]

    def benchmark(self, as_of):
        return 3500.0, 3480.0

    def qfq_versions(self, security_id, as_of, limit=260):
        return list(getattr(self, 'versions', ('fixture_v1',)))

    def liquidity_floor(self, as_of, quantile=0.3, min_yi=1.5):
        return 1.5

    def boards(self, codes, as_of, membership_date=None, score_date=None):
        return {code: {'name': BOARDS[int(code) % len(BOARDS)], 'type': 'industry',
                       'strength': 70.0, 'money': 60.0, 'members': self.count,
                       'version': 'fixture_v1', 'metadata': {},
                       'industry': {'name': '银行业', 'board_id': 'fixture:bank',
                                    'members': self.count}}
                for code in codes}

    def board_members(self, names, as_of):
        return {name: [item['code'] for item in self.items
                       if BOARDS[int(item['code']) % len(BOARDS)] == name]
                for name in names}

    def board_flow(self, name, as_of, codes):
        self.board_flow_calls = getattr(self, 'board_flow_calls', 0) + 1
        return {'net_inflow_yi': 1.0, 'net_ratio_pct': 0.5, 'avg_pct': 1.0,
                'amount_yi': 100.0, 'amount_change': 0.1, 'member_count': len(codes)}

    def reports(self, security_id, as_of):
        code = int(security_id.split(':')[1])
        return [
            {'report_date': date(2026, 3, 31), 'publish_date': date(2026, 4, 28),
             'eps': 0.30, 'bps': 10.0, 'roe': 10.0, 'revenue': 1.0,
             'net_profit': 1.0, 'fiscal_period': '2026一季报',
             'std': '{"total_operating_rev_yoy": 20, "net_profit_attr_parent_yoy": 25, "debt_asset_ratio": 40}'},
            {'report_date': date(2025, 12, 31), 'publish_date': date(2026, 3, 20),
             'eps': 1.00, 'bps': 9.0, 'roe': 12.0, 'revenue': 4.0,
             'net_profit': 4.0, 'fiscal_period': '2025年报', 'std': '{}'},
            {'report_date': date(2025, 3, 31), 'publish_date': date(2025, 4, 28),
             'eps': 0.20, 'bps': 8.0, 'roe': 8.0, 'revenue': 1.0,
             'net_profit': 1.0, 'fiscal_period': '2025一季报', 'std': '{}'},
        ]


class FakeModel:
    def __init__(self):
        self.source = SimpleNamespace(describe=lambda: {
            'component': 'xgb_model_runtime', 'status': 'available'})

    def infer(self, frame, *, security_id, as_of_date, decision_time, evidence,
              parameter_hash, adjustment_anchor, adjustment_method, volume_unit, amount_unit):
        probability = CONTRACTS.ProbabilityInput(
            0.55, 0.55, 'fixture_model', 'fixture_calibration', parameter_hash,
            date(2026, 9, 1), CONTRACTS.Evidence(
                'fixture_model', 'v1', as_of_date,
                datetime.combine(as_of_date, time(16, 0), TZ)))
        return SimpleNamespace(probability_input=probability)


class FakeBoardFlowReader:
    source = 'sina'

    def __init__(self, flows=None):
        self.flows = flows if flows is not None else {
            name: self.flow(name, 200_000_000.0) for name in BOARDS}

    @staticmethod
    def flow(name, net, observed_at='2026-10-30T08:00:00+00:00'):
        score = round(50.0 + max(-25.0, min(25.0, net / 1e8 * 2.5)), 2)
        return {
            'board_name': name, 'board_type': 'concept', 'source': 'sina',
            'as_of_date': AS_OF.isoformat(),
            'observed_at': observed_at,
            'available_at': datetime.fromisoformat(observed_at),
            'factor_version': 'board_flow_v1', 'source_quality': 'ok',
            'real_main_flow': net, 'real_main_flow_yi': net / 1e8,
            'real_main_flow_ratio': 11.11, 'board_flow_score': score,
        }

    def latest(self, as_of_date, board_names=None):
        names = set(board_names or self.flows)
        return {name: value for name, value in self.flows.items() if name in names}


class SourcePgAdapterTests(unittest.TestCase):
    def build(self, count=60, reader=None, **kwargs):
        adapter = ADAPTER.SourcePgFunnelInputs(
            reader or FakeReader(count),
            parameters=PARAMETERS, model=FakeModel(),
            feature_builder=lambda frame: frame, as_of_date=AS_OF,
            decision_time=datetime(2026, 10, 30, 20, 0, tzinfo=TZ),
            universe_limit=count,
            name_map={f'{i:06d}': f'测试股票{i}' for i in range(count)}, **kwargs)
        return adapter

    def test_loads_bounded_inputs_and_runs(self):
        adapter = self.build()
        context, market, stocks = adapter.load('fixture-run', Decimal('1000000'))
        self.assertEqual(len(stocks), 60)
        self.assertEqual(len(context.trading_dates), 200)
        self.assertEqual(context.trading_dates[-1], AS_OF)
        self.assertEqual(market.sector_sample_count, 60)
        self.assertTrue(market.allowed_sectors)
        for stock in stocks:
            self.assertEqual(len(stock.qfq_bars), 200)
            self.assertTrue(stock.probability.raw_probability == 0.55)
            self.assertLessEqual(stock.raw_evidence.available_at, context.decision_time)
            self.assertEqual(stock.qfq_bars.date.iloc[-1], AS_OF)
        result = FunnelScanner(PARAMETERS, indicators=INDICATORS).run(context, market, stocks)
        self.assertIn(result.status, ('completed', 'partial'))
        self.assertEqual(len(result.candidates), 60)
        self.assertTrue(any(candidate.scores for candidate in result.candidates))
        for candidate in result.candidates:
            for value in candidate.scores.values():
                self.assertFalse(isinstance(value, float) and value != value)

    def test_universe_below_minimum_is_rejected(self):
        adapter = self.build(count=20)
        with self.assertRaises(InputUnavailable):
            adapter.load('fixture-small', Decimal('1000000'))

    def test_preflight_includes_model(self):
        report = self.build().preflight()
        self.assertTrue(report['ready'])
        self.assertEqual(report['parameter_version'], PARAMETERS.version)
        self.assertTrue(any(item.get('component') == 'xgb_model_runtime'
                            for item in report['components']))


    def test_neutral_volume_ratio_mode(self):
        adapter = self.build(volume_ratio_mode='neutral')
        context, market, stocks = adapter.load('fixture-neutral', Decimal('1000000'))
        self.assertTrue(all(stock.sector_input.volume_ratio == 1.0 for stock in stocks))
        self.assertEqual(adapter.last_report['volume_ratio_mode'], 'neutral')

    def test_source_missing_fundamental_mode_is_explicit(self):
        adapter = self.build(fundamental_mode='source_missing')
        context, market, stocks = adapter.load('fixture-source-missing', Decimal('1000000'))
        for stock in stocks:
            self.assertEqual(stock.fundamental.revenue_growth_pct, 0.0)
            self.assertEqual(stock.fundamental.roe_pct, 0.0)
            self.assertEqual(stock.fundamental.northbound_ratio_pct, 0.0)
            self.assertEqual(stock.fundamental.evidence.source,
                             'source_financial_metrics_missing')
        self.assertEqual(adapter.last_report['fundamental_mode'], 'source_missing')

    def test_mixed_qfq_versions_are_retained_in_evidence(self):
        reader = FakeReader(60)
        reader.versions = ('v1', 'v1_rebuild_20260824')
        adapter = self.build(reader=reader)
        context, market, stocks = adapter.load('fixture-mixed-qfq', Decimal('1000000'))
        self.assertEqual(stocks[0].qfq_evidence.version, 'v1+v1_rebuild_20260824')

    def test_snapshot_board_flow_mode_uses_real_flow(self):
        reader = FakeReader(60)
        flows = FakeBoardFlowReader({
            name: FakeBoardFlowReader.flow(name, -100_000_000.0) for name in BOARDS})
        adapter = self.build(reader=reader, board_flow_mode='snapshot',
                             board_flow_reader=flows)
        context, market, stocks = adapter.load('fixture-board-flow', Decimal('1000000'))
        self.assertEqual(getattr(reader, 'board_flow_calls', 0), 0)
        for stock in stocks:
            sector = stock.sector_input
            self.assertAlmostEqual(sector.board_flow_score, 47.5)
            self.assertAlmostEqual(sector.board_net_inflow_yi, -1.0)
            self.assertEqual(sector.evidence.source, 'board_flow_snapshot:sina')
            self.assertIn('board_flow_v1@', sector.evidence.version)
            self.assertTrue(sector.evidence.version.endswith(':ok'))
        self.assertEqual(adapter.last_report['board_flow_mode'], 'snapshot')
        self.assertEqual(adapter.last_report['board_flow_source'], 'sina')
        self.assertEqual(adapter.last_report['board_flow_available_boards'], len(BOARDS))
        self.assertEqual(adapter.last_report['board_flow_phase'], 'after_close')
        self.assertEqual(adapter.last_report['board_flow_observed_at'],
                         '2026-10-30T08:00:00+00:00')

    def test_snapshot_mode_missing_board_is_unavailable_not_aggregated(self):
        reader = FakeReader(150)
        flows = FakeBoardFlowReader({
            name: FakeBoardFlowReader.flow(name, 200_000_000.0)
            for name in BOARDS[:2]})
        adapter = self.build(count=150, reader=reader, board_flow_mode='snapshot',
                             board_flow_reader=flows)
        context, market, stocks = adapter.load('fixture-board-flow-missing',
                                               Decimal('1000000'))
        self.assertGreaterEqual(len(stocks), 50)
        skipped = [reason for _, reason in adapter.last_report['skipped']]
        self.assertTrue(any('board flow snapshot unavailable' in reason
                            for reason in skipped))
        self.assertEqual(adapter.last_report['board_flow_missing_boards'], [BOARDS[2]])

    def test_snapshot_mode_requires_explicit_reader(self):
        with self.assertRaises(ValueError):
            self.build(board_flow_mode='snapshot')

    def test_intraday_board_flow_is_rejected_by_default(self):
        flows = FakeBoardFlowReader({
            name: FakeBoardFlowReader.flow(name, 200_000_000.0,
                                           '2026-10-30T02:00:00+00:00')
            for name in BOARDS})
        adapter = self.build(board_flow_mode='snapshot', board_flow_reader=flows)
        with self.assertRaises(InputUnavailable):
            adapter.load('fixture-board-flow-intraday', Decimal('1000000'))

    def test_intraday_board_flow_requires_explicit_opt_in(self):
        flows = FakeBoardFlowReader({
            name: FakeBoardFlowReader.flow(name, 200_000_000.0,
                                           '2026-10-30T02:00:00+00:00')
            for name in BOARDS})
        adapter = self.build(board_flow_mode='snapshot', board_flow_reader=flows,
                             require_after_close=False)
        context, market, stocks = adapter.load('fixture-board-flow-intraday-ok',
                                               Decimal('1000000'))
        self.assertEqual(len(stocks), 60)
        self.assertEqual(adapter.last_report['board_flow_phase'], 'intraday')

    def test_member_aggregate_mode_rejects_snapshot_reader(self):
        with self.assertRaises(ValueError):
            self.build(board_flow_reader=FakeBoardFlowReader())


if __name__ == '__main__':
    unittest.main()
