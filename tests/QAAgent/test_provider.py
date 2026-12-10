"""模型客户端构造与连通性失败路径（不依赖真实模型服务）。"""

from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import AgentProviderError, AgentUnavailable
from QUANTAXIS.QAAgent.provider import build_chat_model, probe

PROVIDER = {
    "label": "测试",
    "type": "openai_compatible",
    "base_url": "http://127.0.0.1:9/v1",
    "model": "fake-model",
    "temperature": 0,
    "timeout_s": 2,
    "api_key": "sk-test-000000",
}


class ProviderTests(unittest.TestCase):
    def test_builds_openai_compatible_client(self):
        model = build_chat_model(PROVIDER)
        self.assertEqual(getattr(model, "model_name", None) or getattr(model, "model", None),
                         "fake-model")

    def test_missing_key_rejected(self):
        with self.assertRaises(AgentUnavailable):
            build_chat_model(dict(PROVIDER, api_key=""))

    def test_ollama_uses_placeholder_key(self):
        model = build_chat_model(dict(PROVIDER, type="ollama", api_key="",
                                      base_url="http://127.0.0.1:11434/v1"))
        self.assertIsNotNone(model)

    def test_probe_reports_connection_failure_without_leaking_key(self):
        with self.assertRaises(AgentProviderError) as caught:
            probe(PROVIDER)
        message = str(caught.exception)
        self.assertNotIn("sk-test-000000", message)
        self.assertTrue(message)


if __name__ == "__main__":
    unittest.main()
