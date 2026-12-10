"""持久化契约（真实 MongoDB，默认跳过）。

启用方式：
    QA_AGENT_TEST_MONGO=1 MONGODB_URI=<uri> python -m unittest ...
使用 ``quantaxis`` 库中的 ``agent_*`` 集合，并以独立 environment 标记隔离；
每个用例结束按 environment 删除测试文档，不触碰行情、账户与 dev/prod 配置。
"""

from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from uuid import uuid4

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QASU.agent.repository import (AgentRepository,
                                             AgentRepositoryError)

ENABLED = os.getenv("QA_AGENT_TEST_MONGO") == "1"
URI = os.getenv("MONGODB_URI", "")
COLLECTIONS = ("agent_settings", "agent_runs", "agent_messages", "agent_tool_calls")


@unittest.skipUnless(ENABLED and URI, "set QA_AGENT_TEST_MONGO=1 and MONGODB_URI to run")
class RepositoryTests(unittest.TestCase):
    environments: set[str] = set()

    @classmethod
    def setUpClass(cls):
        from pymongo import MongoClient
        cls.client = MongoClient(URI, serverSelectionTimeoutMS=5000)
        cls.client.admin.command("ping")
        cls.database = cls.client.quantaxis

    @classmethod
    def tearDownClass(cls):
        for environment in cls.environments:
            for name in COLLECTIONS:
                cls.database[name].delete_many({"environment": environment})
        cls.client.close()

    def setUp(self):
        self.environment = f"agent-test-{uuid4().hex[:8]}"
        self.environments.add(self.environment)
        self.repo = AgentRepository(self.database, environment=self.environment)
        self.repo.initialize()

    def tearDown(self):
        for name in COLLECTIONS:
            self.database[name].delete_many({"environment": self.environment})

    def test_initialize_creates_four_collections(self):
        names = set(self.database.list_collection_names())
        self.assertTrue(set(COLLECTIONS) <= names)

    def test_settings_roundtrip_and_version(self):
        document = self.repo.save_settings({
            "active": "p",
            "providers": {"p": {"label": "P", "type": "openai_compatible",
                                "base_url": "https://example.com/v1", "model": "m",
                                "temperature": 0, "max_steps": 6, "timeout_s": 60,
                                "api_key": "sk-secret"}}})
        self.assertEqual(document["config_version"], 1)
        self.assertEqual(document["environment"], self.environment)
        again = self.repo.save_settings({"active": "p",
                                         "providers": document["providers"]})
        self.assertEqual(again["config_version"], 2)
        stored = self.repo.settings()
        self.assertEqual(stored["providers"]["p"]["api_key"], "sk-secret")
        self.assertEqual(stored["active"], "p")

    def test_run_lifecycle_and_readback(self):
        run_id = f"agent_{uuid4().hex[:16]}"
        self.repo.start_run({"run_id": run_id, "question": "测试问题",
                             "status": "running", "as_of": "2026-12-04",
                             "created_at": "2026-12-04T10:00:00+00:00"})
        self.repo.append_messages(run_id, [
            {"role": "human", "content": "测试问题"},
            {"role": "ai", "content": "结论"},
        ])
        self.repo.record_tool_calls(run_id, [
            {"tool": "market.bars", "status": "ok", "as_of": "2026-12-04"},
        ])
        self.repo.finish_run(run_id, "completed", answer="结论", tool_count=1)
        run = self.repo.get_run(run_id)
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["answer"], "结论")
        self.assertEqual([m["seq"] for m in self.repo.messages(run_id)], [0, 1])
        self.assertEqual(len(self.repo.tool_calls(run_id)), 1)
        self.assertEqual(len(self.repo.list_runs(5)), 1)

    def test_duplicate_sequence_rejected(self):
        run_id = f"agent_{uuid4().hex[:16]}"
        self.repo.start_run({"run_id": run_id, "question": "q", "status": "running",
                             "created_at": "2026-12-04T10:00:00+00:00"})
        self.repo.append_messages(run_id, [{"role": "human", "content": "a"}])
        with self.assertRaises(AgentRepositoryError):
            self.repo.append_messages(run_id, [{"role": "human", "content": "b"}])

    def test_environment_isolation(self):
        other_environment = f"agent-test-{uuid4().hex[:8]}"
        self.environments.add(other_environment)
        other = AgentRepository(self.database, environment=other_environment)
        other.save_settings({"active": "p", "providers": {"p": {
            "type": "ollama", "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen", "api_key": ""}}})
        try:
            self.assertIsNone(self.repo.settings())
            self.assertIsNotNone(other.settings())
        finally:
            for name in COLLECTIONS:
                self.database[name].delete_many({"environment": other_environment})

    def test_wrong_database_rejected(self):
        with self.assertRaises(ValueError):
            AgentRepository(SimpleNamespace(name="other"), environment=self.environment)


if __name__ == "__main__":
    unittest.main()
