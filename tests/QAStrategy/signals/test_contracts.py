"""信号消息契约：分类目录、设置校验与消息文档。"""
from __future__ import annotations

import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.signals.contracts import (
    CATALOG, SCOPES, SEVERITIES, SignalMessage, SignalSettingsError, catalog,
    default_settings, merge_settings, message_id, sanitize, validate_settings)


class SettingsTests(unittest.TestCase):
    def test_defaults_cover_every_channel_with_explicit_types_and_params(self):
        settings = default_settings()
        self.assertEqual(set(settings["channels"]), set(CATALOG))
        for channel, spec in CATALOG.items():
            self.assertEqual(set(settings["channels"][channel]["types"]), set(spec["types"]))
            self.assertEqual(set(settings["channels"][channel]["params"]), set(spec["params"]))
            self.assertTrue(settings["channels"][channel]["enabled"])
        self.assertEqual(settings["scopes"], {"position": True, "watchlist": True, "other": False})
        self.assertEqual(settings["severity_min"], "info")

    def test_partial_payload_merges_without_dropping_other_types(self):
        merged = merge_settings(default_settings(), {
            "channels": {"risk": {"enabled": False,
                                  "types": {"stop_loss": False},
                                  "params": {"stop_loss_pct": 5.5}}},
            "scopes": {"other": True},
            "severity_min": "warning",
        })
        self.assertFalse(merged["channels"]["risk"]["enabled"])
        self.assertFalse(merged["channels"]["risk"]["types"]["stop_loss"])
        self.assertTrue(merged["channels"]["risk"]["types"]["take_profit"])
        self.assertEqual(merged["channels"]["risk"]["params"]["stop_loss_pct"], 5.5)
        self.assertEqual(merged["channels"]["risk"]["params"]["take_profit_pct"], 15.0)
        self.assertTrue(merged["scopes"]["other"])
        self.assertTrue(merged["scopes"]["position"])
        self.assertEqual(merged["severity_min"], "warning")

    def test_rejects_unknown_keys_types_and_out_of_range_values(self):
        cases = [
            {"unknown": True},
            {"channels": {"nope": {"enabled": True}}},
            {"channels": {"chan": {"types": {"S9": True}}}},
            {"channels": {"chan": {"params": {"lookback_bars": 0}}}},
            {"channels": {"chan": {"params": {"lookback_bars": 1.5}}}},
            {"channels": {"chan": {"params": {"basis": "zzz"}}}},
            {"channels": {"vpa": {"params": {"timeframe": "60min"}}}},
            {"channels": {"risk": {"params": {"stop_loss_pct": 80}}}},
            {"channels": {"risk": {"types": {"stop_loss": "yes"}}}},
            {"scopes": {"position": "yes"}},
            {"scopes": {"position": False, "watchlist": False, "other": False}},
            {"severity_min": "fatal"},
            {"channels": {"chan": {"enabled": True, "extra": 1}}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(SignalSettingsError):
                    merge_settings(default_settings(), payload)

    def test_validate_settings_returns_complete_defaults(self):
        settings = validate_settings({"scopes": {"watchlist": False}})
        self.assertFalse(settings["scopes"]["watchlist"])
        self.assertTrue(settings["channels"]["chan"]["enabled"])
        self.assertEqual(set(settings), {"channels", "scopes", "severity_min"})

    def test_catalog_exposes_chinese_labels_for_the_settings_page(self):
        options = catalog()
        self.assertEqual(options["channels"]["chan"]["label"], "缠论信号")
        self.assertEqual(options["channels"]["risk"]["types"][0]["label"], "止损提醒")
        self.assertEqual([item["value"] for item in options["scopes"]], list(SCOPES))
        self.assertEqual([item["value"] for item in options["severities"]], list(SEVERITIES))


class MessageTests(unittest.TestCase):
    def message(self, **patch):
        base = dict(channel="chan", signal_type="S1", scope="position",
                    security_id="SH:600377", as_of="2026-11-13",
                    observed_on="2026-11-11", confirmed_on="2026-11-12",
                    title="缠论一卖 S1 已确认（持仓）", summary="收盘 14.11",
                    severity="critical", direction="bearish", name="宁沪高速")
        base.update(patch)
        return SignalMessage(**base)

    def test_message_id_is_stable_and_uses_the_signal_date(self):
        key = "dev|chan|SH:600377|S1|2026-11-12"
        self.assertEqual(self.message().key("dev"), key)
        self.assertEqual(message_id("dev", "chan", "SH:600377", "S1", "2026-11-12"), key)
        # 同一信号在不同投递日重算，主键不变
        self.assertEqual(self.message(as_of="2026-11-20").key("dev"), key)

    def test_document_carries_labels_scope_and_rule_version(self):
        document = self.message().to_document("dev")
        self.assertEqual(document["_id"], document["message_id"])
        self.assertEqual(document["channel_label"], "缠论信号")
        self.assertEqual(document["signal_label"], "一卖")
        self.assertEqual(document["scope_label"], "持仓")
        self.assertEqual(document["rule_version"], "signal_delivery_v1")
        self.assertEqual(document["signal_date"], "2026-11-12")

    def test_rejects_unknown_channel_type_scope_or_severity(self):
        cases = [
            {"channel": "telegram"},
            {"signal_type": "B9"},
            {"scope": "everyone"},
            {"severity": "fatal"},
        ]
        for patch in cases:
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    self.message(**patch)

    def test_sanitize_replaces_nonfinite_numbers_and_dates(self):
        from datetime import date

        self.assertIsNone(sanitize(float("nan")))
        self.assertIsNone(sanitize(float("inf")))
        self.assertEqual(sanitize(date(2026, 11, 13)), "2026-11-13")
        self.assertEqual(sanitize({"a": [1.5, float("-inf")]}), {"a": [1.5, None]})


if __name__ == "__main__":
    unittest.main()
