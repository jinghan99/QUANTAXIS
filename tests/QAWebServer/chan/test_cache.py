"""有界 TTL 缓存测试（Wave 0.4 / Wave 6）。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan.cache import BoundedCache


class TestBoundedCache(unittest.TestCase):
    def test_set_get(self):
        cache = BoundedCache(ttl=60)
        cache.set(("a",), {"v": 1})
        self.assertEqual(cache.get(("a",)), {"v": 1})

    def test_ttl_zero_disables_cache(self):
        cache = BoundedCache(ttl=0)
        cache.set(("a",), {"v": 1})
        self.assertIsNone(cache.get(("a",)))

    def test_ttl_expiry(self):
        cache = BoundedCache(ttl=10)
        cache.set(("a",), {"v": 1}, now=1000.0)
        self.assertIsNone(cache.get(("a",), now=1011.0))
        self.assertIsNone(cache.get(("a",), now=1011.0))

    def test_lru_eviction(self):
        cache = BoundedCache(ttl=60, max_entries=3)
        for key in "abc":
            cache.set((key,), key)
        cache.get(("a",))          # a 变为最近使用
        cache.set(("d",), "d")     # 淘汰最久未用的 b
        self.assertIsNone(cache.get(("b",)))
        self.assertEqual(cache.get(("a",)), "a")
        self.assertEqual(cache.get(("d",)), "d")
        self.assertEqual(len(cache), 3)

    def test_clear(self):
        cache = BoundedCache(ttl=60)
        cache.set(("a",), 1)
        cache.clear()
        self.assertIsNone(cache.get(("a",)))
        self.assertEqual(len(cache), 0)


if __name__ == "__main__":
    unittest.main()
