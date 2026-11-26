"""Wave 6：params_hash 口径拆分（effective / declared）测试。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from chan.params import DECLARED_ONLY_FIELDS, ChanParams


class TestParamsHashScope(unittest.TestCase):
    def test_default_is_effective(self):
        self.assertEqual(ChanParams().params_hash(), "07f77d0a5b1cd2da")
        self.assertEqual(ChanParams().params_hash(), ChanParams().effective_hash())

    def test_declared_keeps_legacy_hash(self):
        self.assertEqual(ChanParams().declared_hash(), "551e4c7ae0742ba7")

    def test_effective_differs_from_declared(self):
        params = ChanParams()
        self.assertNotEqual(params.params_hash(), params.declared_hash())

    def test_invalid_scope_rejected(self):
        with self.assertRaises(ValueError):
            ChanParams().params_hash("bogus")

    def test_computed_field_changes_effective_hash(self):
        a = ChanParams()
        b = ChanParams(b1_mode="strict")
        self.assertNotEqual(a.params_hash(), b.params_hash())
        self.assertNotEqual(a.effective_hash(), b.effective_hash())
        self.assertNotEqual(a.declared_hash(), b.declared_hash())

    def test_declared_only_field_does_not_change_effective_hash(self):
        base = ChanParams()
        # 这些字段当前代码不读取，改变它们不应改变 effective 哈希（行为未变）
        for name, value in (
            ("z_n_max", 5),
            ("bc_invalidate_n", 30),
            ("pivot_overlap_strict", False),
            ("force_mode", "ma_area"),
            ("ma_pairs", ((5, 20),)),
            ("signal_weights", (0.25, 0.25, 0.25, 0.25)),
        ):
            variant = base.replace(**{name: value})
            self.assertEqual(
                variant.params_hash(), base.params_hash(),
                f"{name} 应被 effective 口径排除",
            )
            self.assertNotEqual(variant.declared_hash(), base.declared_hash())

    def test_declared_only_fields_are_documented(self):
        self.assertIsInstance(DECLARED_ONLY_FIELDS, frozenset)
        self.assertIn("z_n_max", DECLARED_ONLY_FIELDS)
        self.assertNotIn("b1_mode", DECLARED_ONLY_FIELDS)

    def test_bi_basis_hash_values(self):
        params = ChanParams(zs_basis="bi")
        self.assertEqual(params.params_hash(), "809c11f4ebc3aac7")
        self.assertEqual(params.declared_hash(), "d09e37b249297f1b")


if __name__ == "__main__":
    unittest.main()
