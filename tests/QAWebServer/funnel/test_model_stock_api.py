"""Unified stock/model HTTP contracts with a real stock view and registry fixture."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from tests.QAStrategy.funnel.support import PACKAGES, ROOT, WEB, component

MARKET = component(PACKAGES, 'QAFetch', 'market_view')
REGISTRY = component(PACKAGES, 'QASU', 'model_registry').ModelRegistry


class Source:
    def describe(self):
        return {'component': 'xgb_model_runtime', 'status': 'available', 'model_version': 'xgb_test_1'}


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class ModelStockHTTPTests(AsyncHTTPTestCase):
    def get_app(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.tmp = tempfile.TemporaryDirectory()
        manifest_path = Path(self.tmp.name) / 'manifest.json'
        manifest_path.write_text(json.dumps({
            'schema_version': 1, 'mode': 'research', 'model_version': 'xgb_test_1',
            'artifact_file': 'xgb_test_1.json', 'artifact_sha256': 'a' * 64,
            'feature_names': ['ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx'],
            'feature_shift_bars': 1, 'training_end_date_upper_bound': '2026-09-01',
            'availability_date': '2026-09-01', 'label_policy': {'horizon': 10, 'threshold': 0.01},
            'calibration': {'method': 'platt'}, 'source_commit': 'fixture',
            'training_parameter_version_id': 'fixture_v1',
            'training_parameter_config_hash': 'b' * 64,
        }), encoding='utf-8')
        self.registry = REGISTRY(self.db, default_manifest=manifest_path)
        self.registry.initialize()
        self.registry.ensure_default()
        self.db.stock_list.insert_one({'market': 'SZ', 'code': '300390', 'name': '天华新能'})
        self.db.funnel_bar_snapshots.insert_one({
            '_id': 'c' * 32, 'as_of_date': '2026-11-04', 'status': 'partial',
            'security_count': 5578, 'failed_count': 3})
        self.db.funnel_scan_runs.insert_one({
            '_id': 'd' * 32, 'run_id': 'd' * 32, 'environment': 'dev', 'status': 'partial',
            'phase': 'finished', 'parameter_version': 'qa_funnel_source_parity_v1',
            'parameter_hash': '1' * 64, 'created_at': '2026-11-04T09:26:50+00:00',
            'parameters': {'as_of_date': '2026-11-04', 'target_date': '2026-11-05'},
            'preflight': {'components': [{'component': 'funnel_bar_snapshot',
                                          'snapshot_id': 'c' * 32}]}})
        self.db.funnel_scan_candidates.insert_one({
            'run_id': 'd' * 32, 'environment': 'dev', 'security_id': 'SZ:300390',
            'name': '天华新能', 'sector': '锂矿', 'signal': 'watch', 'status': 'evaluated',
            'scores': {'total': 54.5, 'probability': 70.0}, 'reasons': ['watch_potential'],
            'details': {'raw_close': 37.44, 'pct_change': 4.72,
                        'model_version': 'xgb_test_1', 'calibration_version': 'fixture',
                        'adjusted_price_plan': {'entry_price': 33.46, 'stop_loss': 32.47,
                                                'target_price': 49.48}}})
        for index, close in enumerate((35.75, 37.44)):
            for adjustment in ('qfq', 'raw'):
                self.db.funnel_bars.insert_one({
                    'snapshot_id': 'c' * 32, 'security_id': 'SZ:300390',
                    'date': f'2026-11-0{3 + index}', 'adjustment': adjustment,
                    'open': close - 1, 'high': close + 0.2, 'low': close - 1.3,
                    'close': close, 'vol': 1000.0, 'amount': close * 100000,
                    'adj': 1.0, 'anchor': '2026-11-04', 'algorithm': 'fixture'})
        self.executor = ThreadPoolExecutor(max_workers=2)
        def training_window(as_of, horizon=10):
            return {
                'as_of': as_of, 'available_dates': 276,
                'first_date': '2025-09-11', 'last_date': '2026-11-04',
                'recommended': {'train_days': 180, 'valid_days': 30, 'test_days': 30,
                                'gap_days': max(10, horizon), 'horizon': horizon},
                'max_train_days': 186, 'feasible': True,
                'reason': 'fixture',
            }
        manager = SimpleNamespace(
            http_executor=self.executor,
            repository=SimpleNamespace(db=self.db),
            inputs=SimpleNamespace(model_source=Source(), training_window=training_window),
            registry=self.registry,
            market_view=MARKET,
            active_manifest=str(manifest_path),
            reload_model=lambda: {'status': 'available', 'model_version': 'xgb_test_1'},
        )
        self.manager = manager
        return Application(WEB.funnel_routes(manager))

    def tearDown(self):
        self.executor.shutdown(wait=True)
        self.tmp.cleanup()
        super().tearDown()

    def test_model_registry(self):
        payload = json.loads(self.fetch('/strategies/funnel/api/models').body)
        self.assertEqual(payload['active']['model_version'], 'xgb_test_1')
        self.assertEqual(payload['items'][0]['model_version'], 'xgb_test_1')
        self.assertEqual(self.fetch('/strategies/funnel/models').code, 404)
        self.assertEqual(self.fetch('/strategies/funnel/stocks/SZ:300390').code, 404)

    def test_training_window_recommendation(self):
        payload = json.loads(self.fetch(
            '/strategies/funnel/api/models/train/window?as_of=2026-11-04').body)
        self.assertEqual(payload['available_dates'], 276)
        self.assertEqual(payload['recommended']['train_days'], 180)
        self.assertEqual(payload['recommended']['valid_days'], 30)
        self.assertEqual(payload['recommended']['test_days'], 30)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/models/train/window?as_of=invalid').code, 400)

    def test_stock_summary_bars_timeline_and_snapshot(self):
        summary = json.loads(self.fetch(
            '/strategies/funnel/api/stocks/SZ:300390/summary?run_id=' + 'd' * 32).body)
        self.assertEqual(summary['name'], '天华新能')
        self.assertEqual(summary['quote']['raw_close'], 37.44)
        bars = json.loads(self.fetch(
            '/strategies/funnel/api/stocks/SZ:300390/bars?run_id=' + 'd' * 32 + '&limit=300').body)
        self.assertEqual([bar['date'] for bar in bars['bars']], ['2026-11-03', '2026-11-04'])
        timeline = json.loads(self.fetch('/strategies/funnel/api/stocks/SZ:300390/signals').body)
        self.assertEqual(timeline['count'], 1)
        snapshot = json.loads(self.fetch(
            '/strategies/funnel/api/stocks/SZ:300390/signals/' + 'd' * 32).body)
        self.assertEqual(snapshot['candidate']['scores']['total'], 54.5)

    def test_missing_stock_or_model_is_explicit(self):
        self.assertEqual(self.fetch('/strategies/funnel/api/models/xgb_missing').code, 404)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/stocks/SZ:300390/bars?run_id=' + 'e' * 32).code, 400)
        self.assertEqual(self.fetch(
            '/strategies/funnel/api/stocks/SZ:300390/bars?limit=999').code, 400)
