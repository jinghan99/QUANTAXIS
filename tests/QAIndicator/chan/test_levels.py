"""级别映射测试。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from chan.levels import coarser_level, finer_level, is_finer, level_rank


class TestLevels(unittest.TestCase):
    def test_rank(self):
        self.assertLess(level_rank("D"), level_rank("W"))
        self.assertEqual(level_rank("1m"), 0)

    def test_finer(self):
        self.assertEqual(finer_level("D"), "60m")
        self.assertIsNone(finer_level("1m"))

    def test_coarser(self):
        self.assertEqual(coarser_level("D"), "W")
        self.assertIsNone(coarser_level("M"))

    def test_is_finer(self):
        self.assertTrue(is_finer("60m", "D"))
        self.assertFalse(is_finer("W", "D"))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            level_rank("7m")


if __name__ == "__main__":
    unittest.main()
