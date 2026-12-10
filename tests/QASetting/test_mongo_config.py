"""MongoDB 配置解析的纯单元测试：不连接数据库、不写任何集合。"""
from __future__ import annotations

import importlib
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]

# 只注册包骨架，避免执行 QUANTAXIS/__init__.py（会连接 MongoDB 并建索引）。
for _name, _rel in (('QUANTAXIS', 'QUANTAXIS'),
                    ('QUANTAXIS.QASetting', 'QUANTAXIS/QASetting')):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _pkg

mongo_config = importlib.import_module('QUANTAXIS.QASetting.mongo')


class ResolveMongoConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(self._tmp.name)
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in ('QA_DATABASE_CONFIG', 'MONGODB_URI', 'QA_RUNTIME_DIR'):
            os.environ.pop(key, None)

    def write_config(self, payload: dict, name: str = 'database.json') -> pathlib.Path:
        path = self.tmp / name
        path.write_text(json.dumps(payload), encoding='utf-8')
        return path

    def test_explicit_uri_wins(self) -> None:
        os.environ['MONGODB_URI'] = 'mongodb://env-only@192.168.1.35:27017'
        resolved = mongo_config.resolve_mongo_config('mongodb://explicit@192.168.1.35:27017')
        self.assertEqual(resolved.uri, 'mongodb://explicit@192.168.1.35:27017')
        self.assertEqual(resolved.source, 'argument')

    def test_database_config_file_beats_environment(self) -> None:
        path = self.write_config({'uri': 'mongodb://file@192.168.1.35:27017',
                                  'database': 'quantaxis'})
        os.environ['QA_DATABASE_CONFIG'] = str(path)
        os.environ['MONGODB_URI'] = 'mongodb://env@192.168.1.35:27017'
        resolved = mongo_config.resolve_mongo_config()
        self.assertEqual(resolved.uri, 'mongodb://file@192.168.1.35:27017')
        self.assertEqual(resolved.source, str(path))

    def test_environment_uri_used_when_no_file_configured(self) -> None:
        os.environ['MONGODB_URI'] = 'mongodb://env@192.168.1.35:27017'
        resolved = mongo_config.resolve_mongo_config()
        self.assertEqual(resolved.uri, 'mongodb://env@192.168.1.35:27017')
        self.assertEqual(resolved.source, 'MONGODB_URI')

    def test_runtime_directory_file_is_last_resort(self) -> None:
        self.write_config({'uri': 'mongodb://runtime@192.168.1.35:27017',
                           'database': 'quantaxis_dev'})
        os.environ['QA_RUNTIME_DIR'] = str(self.tmp)
        resolved = mongo_config.resolve_mongo_config()
        self.assertEqual(resolved.uri, 'mongodb://runtime@192.168.1.35:27017')
        self.assertEqual(resolved.database, 'quantaxis_dev')

    def test_missing_configuration_never_falls_back_to_localhost(self) -> None:
        os.environ['QA_RUNTIME_DIR'] = str(self.tmp / 'absent')
        with self.assertRaises(RuntimeError) as ctx:
            mongo_config.resolve_mongo_config()
        message = str(ctx.exception)
        self.assertIn(str(self.tmp / 'absent' / 'database.json'), message)
        self.assertIn('localhost', message)  # 只出现在"不回退"的说明里
        self.assertNotIn('mongodb://localhost', message)

    def test_empty_uri_in_file_is_rejected(self) -> None:
        path = self.write_config({'uri': '   '})
        os.environ['QA_DATABASE_CONFIG'] = str(path)
        with self.assertRaises(ValueError):
            mongo_config.resolve_mongo_config()

    def test_server_property_hides_credentials(self) -> None:
        resolved = mongo_config.MongoConfig(
            uri='mongodb://user:secret@192.168.1.35:27017/?authSource=admin')
        self.assertEqual(resolved.server, '192.168.1.35:27017')
        self.assertNotIn('secret', resolved.server)


class DailyBarLoaderConfigTests(unittest.TestCase):
    """缠论读取器必须复用运行时配置，而不是假设 HOME 下存在 database.json。"""

    def test_loader_uses_environment_uri(self) -> None:
        loader = self._load_loader_module()
        fake_client = mock.MagicMock(name='MongoClient')
        fake_pymongo = types.ModuleType('pymongo')
        fake_pymongo.MongoClient = fake_client  # type: ignore[attr-defined]
        with mock.patch.dict(os.environ,
                             {'MONGODB_URI': 'mongodb://env@192.168.1.35:27017'}), \
                mock.patch.dict(sys.modules, {'pymongo': fake_pymongo}):
            bar_loader = loader.DailyBarLoader(environment='dev')
        self.assertEqual(bar_loader.uri, 'mongodb://env@192.168.1.35:27017')
        self.assertEqual(bar_loader.config_source, 'MONGODB_URI')
        fake_client.assert_called_once()
        self.assertEqual(fake_client.call_args.args[0], 'mongodb://env@192.168.1.35:27017')

    @staticmethod
    def _load_loader_module():
        for name, rel in (('QUANTAXIS.QAFetch', 'QUANTAXIS/QAFetch'),
                          ('QUANTAXIS.QAData', 'QUANTAXIS/QAData'),
                          ('QUANTAXIS.QAIndicator', 'QUANTAXIS/QAIndicator')):
            if name not in sys.modules:
                pkg = types.ModuleType(name)
                pkg.__path__ = [str(ROOT / rel)]  # type: ignore[attr-defined]
                sys.modules[name] = pkg
        return importlib.import_module('QUANTAXIS.QAFetch.chan.loader')


if __name__ == '__main__':
    unittest.main()
