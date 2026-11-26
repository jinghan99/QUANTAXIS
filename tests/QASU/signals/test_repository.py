"""信号消息持久化测试（mongomock，不连共享库）。"""
from __future__ import annotations

import unittest

import mongomock

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QASU.signals.repository import SignalRepository
from QUANTAXIS.QAStrategy.signals.contracts import SignalMessage, SignalSettingsError


def message(**patch):
    base = dict(
        channel="chan", signal_type="S2", scope="position", security_id="SH:600018",
        name="上港集团", as_of="2026-11-13", observed_on="2026-11-10",
        confirmed_on="2026-11-11", severity="critical", direction="bearish",
        title="缠论二卖 S2 已确认（持仓）", summary="收盘 5.73",
        metrics={"close": 5.73}, link="/strategies/chan?security=SH:600018",
        source={"channel": "chan"},
    )
    base.update(patch)
    return SignalMessage(**base)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient().quantaxis
        self.repo = SignalRepository(self.db, environment="dev")
        self.repo.initialize()

    def test_initializes_unique_message_index_and_query_indexes(self):
        indexes = self.db.signal_messages.index_information()
        self.assertTrue(indexes["message_id_1"]["unique"])
        self.assertIn("env_delivered_1", indexes)
        self.assertIn("env_read_1", indexes)
        self.assertIn("env_security_1", indexes)

    def test_upsert_is_idempotent_and_preserves_read_state(self):
        document = message().to_document("dev")
        first = self.repo.upsert_messages([document], delivered_at="2026-11-14T10:00:00+00:00")
        self.assertEqual(first, {"inserted": 1, "updated": 0})
        stored = self.db.signal_messages.find_one({"_id": document["_id"]})
        delivered_at = stored["delivered_at"]
        self.assertIsNone(stored["read_at"])

        self.assertEqual(self.repo.mark_read([document["_id"]]), 1)
        self.assertEqual(self.repo.mark_read([document["_id"]]), 0)

        updated_document = message(summary="收盘 5.80（重新计算）").to_document("dev")
        second = self.repo.upsert_messages(
            [updated_document], delivered_at="2026-11-15T10:00:00+00:00")
        self.assertEqual(second, {"inserted": 0, "updated": 1})
        row = self.db.signal_messages.find_one({"_id": document["_id"]})
        self.assertEqual(row["summary"], "收盘 5.80（重新计算）")
        self.assertIsNotNone(row["read_at"], "重复投递不得清空已读状态")
        self.assertEqual(row["delivered_at"], delivered_at, "首次投递时间保持不变")

    def test_message_ids_are_stable_across_environments(self):
        document = message().to_document("dev")
        self.assertEqual(
            document["_id"], "dev|chan|SH:600018|S2|2026-11-11")
        self.assertEqual(document["signal_label"], "二卖")
        self.assertEqual(document["channel_label"], "缠论信号")
        self.assertEqual(document["scope_label"], "持仓")

    def test_list_filters_by_channel_scope_unread_and_severity(self):
        self.repo.upsert_messages([
            message().to_document("dev"),
            message(channel="vpa", signal_type="vpa_event", scope="watchlist",
                    severity="warning", security_id="SH:601899",
                    observed_on="2026-11-09", confirmed_on=None,
                    title="VPA 数据日看空量价事件").to_document("dev"),
            message(channel="risk", signal_type="stop_loss", severity="info",
                    security_id="SH:600377", confirmed_on="2026-11-12"
                    ).to_document("dev"),
        ])
        self.assertEqual(self.repo.list_messages(channel="chan")["total"], 1)
        watchlist = self.repo.list_messages(scope="watchlist")
        self.assertEqual(watchlist["total"], 1)
        self.assertEqual(watchlist["items"][0]["security_id"], "SH:601899")
        self.assertEqual(self.repo.list_messages(severity_min="warning")["total"], 2)
        self.assertEqual(self.repo.list_messages(unread=True)["total"], 3)
        self.repo.mark_read(["dev|chan|SH:600018|S2|2026-11-11"])
        self.assertEqual(self.repo.list_messages()["unread"], 2)
        with self.assertRaises(ValueError):
            self.repo.list_messages(limit=0)
        with self.assertRaises(ValueError):
            self.repo.list_messages(channel="nope")
        # 显示过滤：关闭的类型/范围不再出现在消息流，历史文档仍保留在库中
        self.assertEqual(self.repo.list_messages(types=[("chan", "S2")])["total"], 1)
        self.assertEqual(self.repo.list_messages(types=[])["total"], 0)
        self.assertEqual(self.repo.list_messages(scopes=["watchlist"])["total"], 1)
        self.assertEqual(self.repo.list_messages(scopes=[])["total"], 0)
        self.assertEqual(self.repo.summary(types=[("vpa", "vpa_event")])["total"], 1)
        self.assertEqual(self.repo.summary(types=[("chan", "S2")])["total"], 1)
        self.assertEqual(self.repo.summary(types=[("chan", "S2")])["unread"], 0)

    def test_summary_groups_by_channel_and_scope(self):
        self.repo.upsert_messages([
            message().to_document("dev"),
            message(channel="vpa", signal_type="vpa_event", scope="watchlist",
                    security_id="SH:601899", observed_on="2026-11-09",
                    confirmed_on=None).to_document("dev"),
        ])
        summary = self.repo.summary()
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["unread"], 2)
        self.assertEqual(summary["by_channel"], {"chan": 1, "vpa": 1})
        self.assertEqual(summary["by_scope"], {"position": 1, "watchlist": 1})

    def test_settings_roundtrip_and_validation(self):
        defaults = self.repo.settings()
        self.assertTrue(defaults["channels"]["chan"]["enabled"])
        self.assertTrue(defaults["scopes"]["position"])
        self.assertFalse(defaults["scopes"]["other"])

        saved = self.repo.save_settings({
            "channels": {"chan": {"enabled": False, "types": {"B1": False},
                                  "params": {"lookback_bars": 5}}},
            "scopes": {"other": True},
        })
        self.assertFalse(saved["channels"]["chan"]["enabled"])
        self.assertFalse(saved["channels"]["chan"]["types"]["B1"])
        self.assertEqual(saved["channels"]["chan"]["params"]["lookback_bars"], 5)
        self.assertTrue(saved["scopes"]["other"])
        self.assertEqual(saved["updated_by"], "user")

        reread = self.repo.settings()
        self.assertEqual(reread["channels"]["chan"]["params"]["lookback_bars"], 5)
        self.assertEqual(reread["channels"]["risk"]["params"]["stop_loss_pct"], 8.0)

        with self.assertRaises(SignalSettingsError):
            self.repo.save_settings({"channels": {"chan": {"params": {"lookback_bars": 999}}}})
        with self.assertRaises(SignalSettingsError):
            self.repo.save_settings({"severity_min": "fatal"})
        with self.assertRaises(SignalSettingsError):
            self.repo.save_settings({"unknown": True})

    def test_delivery_receipts_are_read_back_newest_first(self):
        base = {
            "environment": "dev", "trigger": "manual", "status": "partial",
            "as_of": "2026-11-13", "scopes": ["position"],
            "counts": {"collected": 3, "delivered": 3, "inserted": 2, "updated": 1},
            "sources": [{"source": "chan", "status": "available", "as_of": "2026-11-13",
                         "scanned": 7, "messages": 5, "label": "缠论", "notes": []}],
            "notes": [], "started_at": "2026-11-14T10:00:00+00:00",
            "finished_at": "2026-11-14T10:00:01+00:00", "duration_ms": 1000,
            "dry_run": False, "items": [{"_id": "should-not-be-stored"}],
        }
        self.repo.record_delivery({**base, "delivery_id": "dev-manual-1"})
        self.repo.record_delivery({**base, "delivery_id": "dev-manual-2",
                                   "started_at": "2026-11-14T11:00:00+00:00",
                                   "trigger": "schedule"})
        latest = self.repo.latest_delivery()
        self.assertEqual(latest["delivery_id"], "dev-manual-2")
        self.assertEqual(latest["trigger"], "schedule")
        self.assertNotIn("items", latest)
        self.assertEqual(len(self.repo.recent_deliveries()), 2)
        self.assertEqual(self.db.signal_deliveries.count_documents({}), 2)

    def test_unknown_message_field_is_not_silently_coerced(self):
        with self.assertRaises(ValueError):
            message(channel="vpa", signal_type="B1")
        with self.assertRaises(ValueError):
            message(channel="chan", signal_type="S9")


if __name__ == "__main__":
    unittest.main()
