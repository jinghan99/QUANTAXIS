"""Model-source readiness contracts; no source or market writes."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from tests.QAStrategy.funnel.support import PACKAGES
from run._funnel_packages import component
MODEL_SOURCE = component(PACKAGES, 'QAFetch', 'model')

class ModelSourceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.source = MODEL_SOURCE.ModelArtifactSource()

    def test_artifact_runtime_and_hash(self):
        report = self.source.describe()
        self.assertEqual(report['status'], 'available', report)
        self.assertEqual(report['runtime_version'], '3.2.0')
        self.assertEqual(report['artifact_sha256'], '77c67a7ac7d260e2731f2a0ec93c09b8cb1023851eea1a7d27a96ec158d60590')
        self.assertEqual(report['label_horizon_trading_days'], 10)

    def test_corrupt_artifact_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            metadata = self.source.manifest
            shutil.copyfile(self.source.path.parent / metadata['artifact_file'], folder / metadata['artifact_file'])
            (folder / metadata['artifact_file']).write_bytes(b'corrupt fixture')
            (folder / 'manifest.json').write_text(json.dumps(metadata), encoding='utf-8')
            report = MODEL_SOURCE.ModelArtifactSource(folder / 'manifest.json').describe()
            self.assertEqual(report['status'], 'unavailable')
            self.assertIn('checksum', report['reason'])
