"""参数与哈希测试（对应 C-12.1 / Q1–Q10）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from chan.params import DEFAULT_PARAMS, ChanParams


class TestChanParams(unittest.TestCase):
    def test_default_valid(self):
        p = ChanParams()
        p.validate()  # 不抛异常

    def test_hash_stable(self):
        a = ChanParams().params_hash()
        b = ChanParams().params_hash()
        self.assertEqual(a, b)
        self.assertEqual(len(a), 16)
        int(a, 16)  # 必须是十六进制

    def test_hash_changes_with_mode(self):
        a = ChanParams().params_hash()
        b = ChanParams(bi_mode="new").params_hash()
        self.assertNotEqual(a, b)

    def test_hash_ignores_float_noise(self):
        a = ChanParams(fx_weights=(0.2, 0.25, 0.25, 0.15, 0.15)).params_hash()
        b = ChanParams(fx_weights=(0.2000000001, 0.25, 0.25, 0.15, 0.15)).params_hash()
        self.assertEqual(a, b)

    def test_invalid_mode_raises(self):
        with self.assertRaises(ValueError):
            ChanParams(bi_mode="xxx").validate()

    def test_invalid_weights_raises(self):
        with self.assertRaises(ValueError):
            ChanParams(fx_weights=(0.5, 0.5, 0.5, 0.5, 0.5)).validate()

    def test_default_params_frozen(self):
        self.assertEqual(DEFAULT_PARAMS.params_hash(), ChanParams().params_hash())

    def test_replace_keeps_hash_when_same(self):
        p = ChanParams()
        self.assertEqual(p.replace().params_hash(), p.params_hash())


if __name__ == "__main__":
    unittest.main()
