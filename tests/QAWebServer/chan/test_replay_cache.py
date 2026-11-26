"""R4：回放缓存单元测试（纯内存，不启动 Tornado）。"""
from __future__ import annotations

import threading
import time
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAWebServer.chan.replay_cache import ReplayCache


class TestReplayCache(unittest.TestCase):
    def test_miss_then_hit(self):
        cache = ReplayCache(ttl=60)
        calls = {"n": 0}

        def compute():
            calls["n"] += 1
            return {"status": "available", "steps": [1]}

        payload, state = cache.get(("SH600000", 60), compute)
        self.assertEqual(state, "miss")
        self.assertEqual(payload["steps"], [1])
        payload2, state2 = cache.get(("SH600000", 60), compute)
        self.assertEqual(state2, "hit")
        self.assertEqual(calls["n"], 1)

    def test_key_isolation(self):
        cache = ReplayCache(ttl=60)
        cache.get(("A", 60), lambda: {"steps": [1]})
        payload, state = cache.get(("A", 120), lambda: {"steps": [2]})
        self.assertEqual(state, "miss")
        self.assertEqual(payload["steps"], [2])
        self.assertEqual(cache.get(("B", 60), lambda: {"steps": [3]})[0]["steps"], [3])

    def test_ttl_expiry_recomputes(self):
        cache = ReplayCache(ttl=0)
        calls = {"n": 0}

        def compute():
            calls["n"] += 1
            return {"steps": [calls["n"]]}

        cache.get(("X", 60), compute)
        time.sleep(0.01)
        payload, state = cache.get(("X", 60), compute)
        self.assertEqual(state, "miss")
        self.assertEqual(payload["steps"], [2])

    def test_single_flight_returns_warming(self):
        cache = ReplayCache(ttl=60, wait_seconds=0.05)
        started = threading.Event()
        release = threading.Event()

        def slow_compute():
            started.set()
            release.wait(1.0)
            return {"steps": [1]}

        result = {}

        def owner():
            result["owner"] = cache.get(("K", 60), slow_compute)

        thread = threading.Thread(target=owner)
        thread.start()
        started.wait(1.0)
        payload, state = cache.get(("K", 60), lambda: {"steps": [99]})
        self.assertEqual(state, "warming")
        self.assertIsNone(payload)
        release.set()
        thread.join(2.0)
        self.assertEqual(result["owner"][1], "miss")
        self.assertEqual(cache.get(("K", 60), lambda: {"steps": [99]})[1], "hit")

    def test_warming_payload_is_explicit(self):
        cache = ReplayCache()
        payload = cache.warming_payload()
        self.assertEqual(payload["status"], "warming")
        self.assertEqual(payload["meta"]["cache"], "warming")
        self.assertEqual(payload["steps"], [])


if __name__ == "__main__":
    unittest.main()
