"""运行环境单一来源：未设置或非法时必须报错，不能回落到 dev。"""
import importlib.util
import os
import pathlib
import unittest
from unittest import mock

MODULE_PATH = pathlib.Path(__file__).resolve().parents[2] / 'QUANTAXIS/QAUtil/runtime_env.py'
spec = importlib.util.spec_from_file_location('runtime_env_under_test', MODULE_PATH)
runtime_env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime_env)


class RuntimeEnvTests(unittest.TestCase):
    def test_unset_raises_instead_of_defaulting_to_dev(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                runtime_env.current_environment()

    def test_invalid_value_raises(self):
        with mock.patch.dict(os.environ, {runtime_env.ENV_VAR: 'staging'}, clear=True):
            with self.assertRaises(RuntimeError):
                runtime_env.current_environment()

    def test_set_then_read_round_trip(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(runtime_env.set_environment(' prod '), 'prod')
            self.assertEqual(runtime_env.current_environment(), 'prod')

    def test_resolve_prefers_explicit_value(self):
        with mock.patch.dict(os.environ, {runtime_env.ENV_VAR: 'dev'}, clear=True):
            self.assertEqual(runtime_env.resolve_environment('prod'), 'prod')

    def test_resolve_falls_back_to_runtime_env_not_dev(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                runtime_env.resolve_environment(None)
        with mock.patch.dict(os.environ, {runtime_env.ENV_VAR: 'prod'}, clear=True):
            self.assertEqual(runtime_env.resolve_environment(None), 'prod')

    def test_set_rejects_unknown_environment(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                runtime_env.set_environment('')


if __name__ == '__main__':
    unittest.main()
