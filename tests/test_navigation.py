"""Retired frontend paths dispatch to the unified portal, without business imports."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class NavigationEntryTests(unittest.TestCase):
    def command(self, relative, *args, cwd=None):
        return subprocess.run([sys.executable, '-I', '-B', '-S', str(ROOT / relative), *args],
                              cwd=cwd or ROOT, capture_output=True, text=True,
                              encoding='utf-8', timeout=10)

    def test_compatibility_paths_offer_only_unified_portal_options(self):
        for path in ('run/start_navigation.py', 'run/start_frontend.py',
                     'local-dev/run_frontend.py', 'local-dev/frontend.py'):
            with self.subTest(path=path):
                result = self.command(path, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('--nginx', result.stdout)
                self.assertIn('--profile', result.stdout)
                self.assertNotIn('--source', result.stdout)
                self.assertNotIn('QARS2', result.stdout)

    def test_old_source_arguments_fail_before_binding_or_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.command('run/start_frontend.py', '--nginx', 'not-an-executable',
                                  '--source', folder, cwd=folder)
            self.assertEqual(result.returncode, 2)
            self.assertIn('unrecognized arguments', result.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_old_snapshot_entry_is_retired_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.command('local-dev/snapshot.py', cwd=folder)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('retired', result.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_service_configuration_rejects_retired_local_prod_before_writes(self):
        result = self.command('local-dev/configure.py', '--profile', 'prod')
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid choice', result.stderr)

    def test_old_combined_smoke_cannot_start_business_services(self):
        result = self.command('tests/smoke_run_launchers.py')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('retired', result.stderr)

if __name__ == '__main__':
    unittest.main()
