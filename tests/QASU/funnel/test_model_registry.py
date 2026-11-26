"""Model registry and training-run contracts with an in-memory Mongo fixture."""
import json
from pathlib import Path
import tempfile
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from tests.QAStrategy.funnel.support import PACKAGES, component

ModelRegistry = component(PACKAGES, 'QASU', 'model_registry').ModelRegistry
ModelRegistryError = component(PACKAGES, 'QASU', 'model_registry').ModelRegistryError


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class ModelRegistryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.tmp = tempfile.TemporaryDirectory()
        manifest = {
            'schema_version': 1, 'mode': 'research', 'model_version': 'xgb_test_1',
            'artifact_file': 'xgb_test_1.json', 'artifact_sha256': 'a' * 64,
            'feature_names': ['ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx'],
            'feature_shift_bars': 1, 'training_end_date_upper_bound': '2026-09-01',
            'availability_date': '2026-09-01', 'label_policy': {'horizon': 10, 'threshold': 0.01},
            'calibration': {'method': 'platt'}, 'source_commit': 'fixture',
            'training_parameter_version_id': 'fixture_v1',
            'training_parameter_config_hash': 'b' * 64,
        }
        self.manifest_path = Path(self.tmp.name) / 'manifest.json'
        self.manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        self.registry = ModelRegistry(self.db, default_manifest=self.manifest_path)
        self.registry.initialize()

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_activation_and_list(self):
        default = self.registry.ensure_default()
        self.assertTrue(default['active'])
        self.assertEqual(self.registry.active_manifest_path(), self.manifest_path)
        self.assertEqual(self.registry.list()[0]['model_version'], 'xgb_test_1')

    def test_register_and_activate_switches_single_active(self):
        self.registry.ensure_default()
        manifest = json.loads(self.manifest_path.read_text(encoding='utf-8'))
        manifest['model_version'] = 'xgb_test_2'
        manifest['artifact_file'] = 'xgb_test_2.json'
        self.registry.register(manifest, manifest_path=self.manifest_path,
                               artifact_path=Path(self.tmp.name) / 'xgb_test_2.json',
                               metrics={'test_auc': 0.6})
        self.registry.activate('xgb_test_2', operator='test')
        active = self.registry.active()
        self.assertEqual(active['_id'], 'xgb_test_2')
        self.assertEqual(self.db.funnel_model_versions.count_documents({'active_key': 'dev:xgboost'}), 1)
        self.assertEqual(self.db.funnel_model_activations.count_documents({}), 1)

    def test_training_run_is_single_active(self):
        self.registry.start_training('run1', {'as_of': '2026-11-04'})
        with self.assertRaises(ModelRegistryError):
            self.registry.start_training('run2', {'as_of': '2026-11-04'})
        self.registry.finish_training('run1', status='success', model_version='xgb_test_2')
        self.assertIsNone(self.registry.active_training())
        self.assertEqual(self.registry.training_run('run1')['status'], 'success')
