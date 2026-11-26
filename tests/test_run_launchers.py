"""Configuration guards and public CLI behavior, without importing QUANTAXIS."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from run._bootstrap import PROJECT_ROOT, load_database_uri, runtime_directory, validate_port

VALID_URI = 'mongodb://quantaxis:test_password@192.168.1.35:27017/?authSource=admin'


class DatabaseConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'database.json'
        self.path.write_text(json.dumps({'uri': VALID_URI}), encoding='utf-8')
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_explicit_file_precedes_environment(self):
        os.environ['MONGODB_URI'] = 'mongodb://localhost:27017'
        self.assertEqual(load_database_uri(self.path), VALID_URI)

    def test_environment_config_file_precedes_uri(self):
        os.environ.update(QA_DATABASE_CONFIG=str(self.path), MONGODB_URI='invalid')
        self.assertEqual(load_database_uri(), VALID_URI)

    def test_complete_authenticated_uri(self):
        os.environ['MONGODB_URI'] = VALID_URI
        self.assertEqual(load_database_uri(), VALID_URI)

    def test_missing_configuration_fails_without_localhost(self):
        os.environ['QA_RUNTIME_DIR'] = self.temp.name + '/missing'
        with self.assertRaisesRegex(RuntimeError, 'configuration missing'):
            load_database_uri()

    def test_rejects_other_server_without_printing_password(self):
        os.environ['MONGODB_URI'] = VALID_URI.replace('192.168.1.35', '127.0.0.1')
        with self.assertRaises(ValueError) as result:
            load_database_uri()
        self.assertNotIn('test_password', str(result.exception))

    def test_rejects_missing_credentials(self):
        os.environ['MONGODB_URI'] = 'mongodb://192.168.1.35:27017/?authSource=admin'
        with self.assertRaisesRegex(ValueError, 'username and password'):
            load_database_uri()

    def test_rejects_wrong_authentication_database(self):
        os.environ['MONGODB_URI'] = VALID_URI.replace('authSource=admin', 'authSource=quantaxis')
        with self.assertRaisesRegex(ValueError, 'authSource'):
            load_database_uri()

    def test_explicit_missing_file_does_not_fall_back(self):
        os.environ['MONGODB_URI'] = VALID_URI
        with self.assertRaises(FileNotFoundError):
            load_database_uri(Path(self.temp.name) / 'missing.json')

    def test_invalid_json_is_exposed(self):
        self.path.write_text('{', encoding='utf-8')
        with self.assertRaises(json.JSONDecodeError):
            load_database_uri(self.path)

    def test_runtime_override_is_platform_independent(self):
        os.environ['QA_RUNTIME_DIR'] = self.temp.name
        self.assertEqual(runtime_directory(), Path(self.temp.name))


class CommandLineTests(unittest.TestCase):
    def test_reload_preserves_collection_environment_and_database_arguments(self):
        from run.start_backend import preserve_reload_arguments
        import tornado.autoreload as autoreload
        originals = [
            ['run/start_backend.py', '--env', 'dev', '--port', '18089', '--enable-collection'],
            ['run/start_backend.py', '--env', 'prod', '--host', '0.0.0.0',
             '--database-config', 'C:/path with spaces/database.json'],
        ]
        for original in originals:
            with self.subTest(argv=original), \
                    patch.object(autoreload, '_reload_hooks', []), \
                    patch.object(autoreload, '_reload_attempted', False), \
                    patch.object(autoreload, '_autoreload_is_main', False), \
                    patch.object(autoreload, '_has_execv', False), \
                    patch.object(sys, 'platform', 'win32'), \
                    patch.object(sys.modules['__main__'], '__spec__', None), \
                    patch.object(sys, 'argv', original.copy()), \
                    patch.object(autoreload.subprocess, 'Popen') as restart, \
                    patch.object(autoreload.os, '_exit'):
                preserve_reload_arguments(sys.argv)
                sys.argv = [original[0], '--address=127.0.0.1', '--port=18089']
                autoreload._reload()
                restart.assert_called_once_with([sys.executable] + original)

    def command(self, script, *args):
        return subprocess.run([sys.executable, str(PROJECT_ROOT / 'run' / script), *args],
            cwd=PROJECT_ROOT, capture_output=True, text=True, encoding='utf-8', timeout=15)

    def test_backend_help_does_not_load_database_or_core(self):
        result = self.command('start_backend.py', '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--database-config', result.stdout)
        self.assertNotIn('QARS2', result.stdout)

    def test_frontend_help(self):
        result = self.command('start_frontend.py', '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--nginx', result.stdout)

    def test_frontend_requires_nginx_before_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.command('start_frontend.py', '--source', folder)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--nginx', result.stderr)

    def test_invalid_port_is_rejected(self):
        result = self.command('start_backend.py', '--port', '70000')
        self.assertEqual(result.returncode, 2)

    def test_port_boundaries(self):
        self.assertEqual(validate_port('1'), 1)
        self.assertEqual(validate_port('65535'), 65535)
        for value in ('0', '65536', '-1', 'text'):
            with self.assertRaises(ValueError):
                validate_port(value)


if __name__ == '__main__':
    unittest.main()
