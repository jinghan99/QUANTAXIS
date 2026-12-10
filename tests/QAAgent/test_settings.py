"""模型配置校验、合并与脱敏（纯计算，不连库）。"""

from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAAgent.contracts import AgentUnavailable
from QUANTAXIS.QAAgent.settings import (SettingsError, active_provider,
                                        mask_key, normalize_settings,
                                        provider_snapshot, sanitize_settings)

OPENAI = {
    "type": "openai_compatible",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "temperature": 0,
    "max_steps": 6,
    "timeout_s": 60,
    "api_key": "sk-1234567890abcdef",
}


class SettingsTests(unittest.TestCase):
    def test_normalize_and_sanitize_masks_key(self):
        normalized = normalize_settings({"active": "deepseek",
                                         "providers": {"deepseek": dict(OPENAI)}})
        self.assertEqual(normalized["active"], "deepseek")
        public = sanitize_settings(normalized)
        provider = public["providers"]["deepseek"]
        self.assertTrue(provider["has_key"])
        self.assertEqual(provider["key_hint"], "sk-1****cdef")
        self.assertNotIn("api_key", provider)
        self.assertNotIn("sk-1234567890abcdef", str(public))

    def test_mask_key_edges(self):
        self.assertEqual(mask_key(None), "")
        self.assertEqual(mask_key("short"), "****")
        self.assertEqual(mask_key("abcdefghijkl"), "abcd****ijkl")

    def test_unknown_fields_rejected(self):
        with self.assertRaises(SettingsError):
            normalize_settings({"active": "x", "providers": {"x": dict(OPENAI)},
                                "extra": 1})
        with self.assertRaises(SettingsError):
            normalize_settings({"providers": {"x": dict(OPENAI, unknown=1)}})

    def test_invalid_values_rejected(self):
        for override in (
            {"base_url": "ftp://example.com"},
            {"base_url": ""},
            {"model": ""},
            {"temperature": 9},
            {"max_steps": 0},
            {"timeout_s": 1},
            {"type": "unknown"},
        ):
            with self.subTest(override=override), self.assertRaises(SettingsError):
                normalize_settings({"providers": {"x": dict(OPENAI, **override)}})

    def test_existing_key_kept_when_masked_or_blank(self):
        existing = normalize_settings({"providers": {"x": dict(OPENAI)}})
        for submitted in ({"api_key": ""}, {"api_key": "sk-1****cdef"}, {}):
            merged = normalize_settings({"providers": {"x": dict(submitted, model="m2")}},
                                        existing)
            self.assertEqual(merged["providers"]["x"]["api_key"], OPENAI["api_key"])
            self.assertEqual(merged["providers"]["x"]["model"], "m2")

    def test_ollama_allows_missing_key_and_defaults_base_url(self):
        normalized = normalize_settings({"providers": {"local": {
            "type": "ollama", "model": "qwen2.5:14b"}}})
        provider = normalized["providers"]["local"]
        self.assertEqual(provider["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(provider["api_key"], "")

    def test_remove_provider_and_active_fallback(self):
        existing = normalize_settings({"active": "a", "providers": {
            "a": dict(OPENAI), "b": dict(OPENAI)}})
        merged = normalize_settings({"remove": ["a"]}, existing)
        self.assertEqual(list(merged["providers"]), ["b"])
        self.assertEqual(merged["active"], "b")

    def test_cannot_remove_last_provider(self):
        existing = normalize_settings({"providers": {"a": dict(OPENAI)}})
        with self.assertRaises(SettingsError):
            normalize_settings({"remove": ["a"]}, existing)

    def test_active_provider_requires_key(self):
        with self.assertRaises(AgentUnavailable):
            active_provider(None)
        with self.assertRaises(AgentUnavailable):
            active_provider({"active": "x", "providers": {
                "x": dict(OPENAI, api_key="")}})

    def test_provider_snapshot_has_no_secret(self):
        normalized = normalize_settings({"providers": {"x": dict(OPENAI)}})
        snapshot = provider_snapshot("x", normalized["providers"]["x"], 3)
        self.assertEqual(snapshot["config_version"], 3)
        self.assertNotIn("api_key", snapshot)
        self.assertNotIn("sk-1234567890abcdef", str(snapshot))


if __name__ == "__main__":
    unittest.main()
