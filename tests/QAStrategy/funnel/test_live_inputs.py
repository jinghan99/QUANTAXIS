"""Mongo live funnel input composition tests; no network or PG."""
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

PACKAGES = load_funnel_packages()
LIVE = component(PACKAGES, 'QAStrategy', 'live_inputs')


class FakeModelSource:
    def describe(self):
        return {'component': 'xgb_model_runtime', 'status': 'available'}


class FakeReader:
    def preflight(self, day):
        return {'status': 'ready', 'ready': True, 'as_of_date': day.isoformat(),
                'components': [{'component': 'funnel_bar_snapshot', 'status': 'stored'}],
                'blocking_reasons': []}


class FakeAdapter:
    calls = []
    instances = []

    def __init__(self, reader, **kwargs):
        self.kwargs = kwargs
        FakeAdapter.calls.append((reader, kwargs))
        FakeAdapter.instances.append(self)

    def load(self, run_id, budget, *, cancelled=None, progress=None):
        self.cancelled = cancelled
        self.progress = progress
        return ('context', 'market', ['stock'])


class FakeFrozenModel:
    def __init__(self, source, feature_builder):
        self.source = source
        self.feature_builder = feature_builder


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class LiveInputTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.db.funnel_bar_snapshots.insert_one({
            '_id': 'snap1', 'as_of_date': '2026-11-03', 'status': 'partial',
            'security_count': 5578, 'created_at': '2026-11-03T14:27:36+00:00'})
        self.inputs = LIVE.MongoLiveFunnelInputs(
            self.db, model_source=FakeModelSource(), feature_builder=lambda frame: frame,
            universe_limit=60)

    def test_defaults_use_latest_snapshot(self):
        result = self.inputs.defaults()
        self.assertEqual(result['as_of_date'], '2026-11-03')
        self.assertEqual(result['target_date'], '2026-11-04')
        self.assertIn('snap1', result['date_semantics'])

    def test_defaults_latest_trade_date_uses_project_calendar(self):
        today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
        older = (today - timedelta(days=3)).isoformat()
        latest = (today - timedelta(days=1)).isoformat()
        self.db.trading_calendar_days.insert_many([
            {'environment': 'dev', 'market': 'SH', 'date': older},
            {'environment': 'dev', 'market': 'SH', 'date': latest},
        ])
        result = self.inputs.defaults()
        self.assertEqual(result['latest_trade_date'], latest)
        self.assertIn(latest, result['date_semantics'])

    def test_preflight_ready_with_live_reader_and_model(self):
        with patch.object(LIVE, 'MongoFunnelReader', lambda *a, **k: FakeReader()):
            report = self.inputs.preflight('2026-11-03')
        self.assertTrue(report['ready'])
        self.assertEqual(report['status'], 'ready')
        self.assertEqual(report['source'], 'MongoDB quantaxis live four-layer inputs')
        self.assertEqual(report['blocking_reasons'], [])

    def test_load_composes_adapter_with_explicit_asof_and_budget(self):
        FakeAdapter.calls.clear()
        with patch.object(LIVE, 'MongoFunnelReader', lambda *a, **k: FakeReader()), \
             patch.object(LIVE, 'SourcePgFunnelInputs', FakeAdapter), \
             patch.object(LIVE, 'BoardFlowSnapshotReader', lambda *a, **k: 'flow'), \
             patch.object(LIVE, 'FrozenXgbModel', FakeFrozenModel):
            result = self.inputs.load(
                {'as_of_date': '2026-11-03', 'target_date': '2026-11-04',
                 'budget_yuan': '1000000'}, 'run1', SimpleNamespace(hash='h'))
        self.assertEqual(result, ('context', 'market', ['stock']))
        self.assertEqual(FakeAdapter.calls[0][1]['universe_limit'], 60)
        self.assertEqual(FakeAdapter.calls[0][1]['board_flow_mode'], 'snapshot')
        self.assertEqual(FakeAdapter.calls[0][1]['as_of_date'].isoformat(), '2026-11-03')
        self.assertEqual(FakeAdapter.calls[0][1]['decision_time'].isoformat(),
                         '2026-11-03T23:59:00+08:00')

    def test_load_forwards_the_cancellation_probe(self):
        FakeAdapter.calls.clear()
        FakeAdapter.instances.clear()
        probe = lambda: False
        progress = lambda done, total: None
        with patch.object(LIVE, 'MongoFunnelReader', lambda *a, **k: FakeReader()), \
             patch.object(LIVE, 'SourcePgFunnelInputs', FakeAdapter), \
             patch.object(LIVE, 'BoardFlowSnapshotReader', lambda *a, **k: 'flow'), \
             patch.object(LIVE, 'FrozenXgbModel', FakeFrozenModel):
            self.inputs.load(
                {'as_of_date': '2026-11-03', 'target_date': '2026-11-04',
                 'budget_yuan': '1000000'}, 'run1', SimpleNamespace(hash='h'),
                cancelled=probe, progress=progress)
        self.assertIs(FakeAdapter.instances[-1].cancelled, probe)
        self.assertIs(FakeAdapter.instances[-1].progress, progress)

    def test_invalid_date_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inputs.preflight('2026-11-3')


if __name__ == '__main__':
    unittest.main()
