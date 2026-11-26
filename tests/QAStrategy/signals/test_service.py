"""信号投递编排测试（假输入/假仓库，不连数据库）。"""
from __future__ import annotations

import copy
import unittest
from datetime import datetime, timezone

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAStrategy.signals.contracts import default_settings
from QUANTAXIS.QAStrategy.signals.service import SignalDeliveryService, SignalUnavailable

AS_OF = "2026-11-13"


def chan_item(signal_type="S1", direction="bearish", state="confirmed",
              confirmed="2026-11-12", observed="2026-11-11"):
    return {
        "status": "available", "as_of": AS_OF, "close": 14.11, "bars": 486,
        "params_hash": "hash-1",
        "signals": [{
            "uid": f"{signal_type}-1", "type": signal_type, "direction": direction,
            "state": state, "observed_on": observed, "confirmed_on": confirmed,
            "price_trigger": 14.07, "price_invalidate": 14.07, "strength": 0.5,
            "grade": "normal", "stage": "startup", "below_zero": False, "touched": True,
        }],
    }


def vpa_scan(security_id="SH:603986", bias="bearish", as_of="2026-11-09"):
    return {
        "security_id": security_id, "name": "兆易创新", "as_of_date": as_of,
        "bias": bias, "attention_score": 20.0,
        "alerts": {"critical": 1, "warning": 2, "info": 3},
        "latest_events": [{"observed_on": as_of, "confirmed_on": None,
                           "kind": "shooting_star", "direction": "bearish",
                           "status": "observed"}],
        "event_count": 12, "last_close": 246.02, "status": "completed",
        "coverage": "full", "evidence_strength": "conflicting", "run_id": "vpa-run-1",
        "probability": {"up_probability": 0.42, "sample_size": 200},
    }


class FakeInputs:
    def __init__(self):
        self.latest = AS_OF
        self.position_rows = {
            "SH:600018": {
                "security_id": "SH:600018", "name": "上港集团", "quantity": 3500.0,
                "average_price": 5.66,
                "accounts": [{"model": "backtest", "account_cookie": "funnel_paper",
                              "quantity": 3500.0, "average_price": 5.66, "name": "上港集团"}],
                "plans": [{"run_id": "run-1", "status": "open", "entry_limit": 5.66,
                           "stop_price": 5.39, "target_price": 6.46,
                           "as_of_date": "2026-11-09"}],
            },
            "SH:600377": {
                "security_id": "SH:600377", "name": "宁沪高速", "quantity": 1400.0,
                "average_price": 13.75, "accounts": [], "plans": [],
            },
        }
        self.watchlist_rows = {"SH:603986": "兆易创新"}
        self.closes = {"SH:600018": {"date": AS_OF, "close": 5.73},
                       "SH:600377": {"date": AS_OF, "close": 14.11}}
        self.vpa_payload = {"status": "available", "as_of": "2026-11-09",
                            "scans": [vpa_scan()], "missing": [], "notes": []}
        market_scan = vpa_scan("SH:601899", "bullish")
        market_scan["latest_events"] = []
        self.vpa_other = {"status": "available", "as_of": "2026-11-09",
                          "scans": [market_scan], "directional": 1, "notes": []}
        self.funnel_run = {
            "run_id": "funnel-run-1", "status": "partial",
            "parameters": {"as_of_date": "2026-11-10"},
            "counts": {"buy": 1, "watch": 0},
            "candidates": [{
                "security_id": "SH:603297", "name": "永新光学", "signal": "buy",
                "scores": {"total": 74.45, "final_rank": 74.0, "probability": 64.43},
                "sector": "仪器仪表制造业", "profile_type": "strong",
                "production_eligible": False, "capacity_pass": True,
                "reasons": ["buy_eligible"],
            }],
        }

    def latest_trade_date(self):
        return self.latest

    def positions(self):
        return copy.deepcopy(self.position_rows), []

    def watchlist(self):
        return dict(self.watchlist_rows)

    def last_closes(self, security_ids, as_of):
        return {key: value for key, value in self.closes.items() if key in set(security_ids)}

    def vpa_scans_for(self, security_ids):
        return copy.deepcopy(self.vpa_payload)

    def vpa_directional(self, limit=50):
        return copy.deepcopy(self.vpa_other)

    def funnel_latest(self, max_candidates=200):
        return copy.deepcopy(self.funnel_run)

    def vpa_summary(self):
        return {"as_of": "2026-11-09", "total": 5561, "bullish": 52, "bearish": 42,
                "status": "available"}

    def funnel_summary(self):
        return {"run_id": "funnel-run-1", "status": "partial", "as_of": "2026-11-10",
                "buy": 15, "watch": 40, "candidates": 55}


class FakeAnalyzer:
    def __init__(self):
        self.items = {"SH:600018": chan_item("S2", "bearish"),
                      "SH:600377": chan_item("S1", "bearish"),
                      "SH:603986": chan_item("B1", "bullish", confirmed="2026-11-10")}
        self.calls = []
        self.status = "available"

    def analyze(self, security_ids, **kwargs):
        self.calls.append((list(security_ids), kwargs))
        return {"status": self.status, "as_of": kwargs.get("as_of"), "basis": "bi",
                "items": {sid: copy.deepcopy(self.items[sid]) for sid in security_ids
                          if sid in self.items},
                "notes": []}


class FakeRepository:
    def __init__(self):
        self.settings_data = default_settings()
        self.written = []
        self.seen = set()
        self.receipts = []

    def settings(self):
        return copy.deepcopy(self.settings_data)

    def upsert_messages(self, documents, delivered_at=None):
        inserted = 0
        for document in documents:
            if document["_id"] not in self.seen:
                self.seen.add(document["_id"])
                inserted += 1
        self.written.append(copy.deepcopy(documents))
        return {"inserted": inserted, "updated": len(documents) - inserted}

    def record_delivery(self, receipt):
        self.receipts.append(copy.deepcopy(receipt))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.inputs = FakeInputs()
        self.analyzer = FakeAnalyzer()
        self.repo = FakeRepository()
        self.service = SignalDeliveryService(
            self.inputs, self.repo, environment="dev", chan_analyzer=self.analyzer,
            clock=lambda: datetime(2026, 11, 14, 10, 0, 0, tzinfo=timezone.utc))

    def test_collects_chan_messages_for_positions_and_watchlist(self):
        result = self.service.collect()
        self.assertEqual(result["as_of"], AS_OF)
        self.assertEqual(result["counts"]["delivered"], 5)
        self.assertEqual(result["counts"]["by_channel"]["chan"], 3)
        chan_only = {message.security_id: message for message in result["messages"]
                     if message.channel == "chan"}
        self.assertEqual(chan_only["SH:600018"].scope, "position")
        self.assertEqual(chan_only["SH:600018"].severity, "critical")
        self.assertEqual(chan_only["SH:603986"].scope, "watchlist")
        self.assertEqual(chan_only["SH:603986"].severity, "info")
        self.assertIn("SH:600018", self.analyzer.calls[0][0])
        self.assertIn("SH:603986", self.analyzer.calls[0][0])
        self.assertEqual(self.analyzer.calls[0][1]["basis"], "bi")
        self.assertEqual(self.analyzer.calls[0][1]["lookback_bars"], 10)

    def test_scope_selection_limits_collection_to_positions(self):
        result = self.service.collect(scopes=["position"])
        self.assertEqual(result["scopes"], ["position"])
        self.assertEqual({message.security_id for message in result["messages"]},
                         {"SH:600018", "SH:600377"})
        self.assertEqual(self.analyzer.calls[0][0], ["SH:600018", "SH:600377"])
        with self.assertRaises(ValueError):
            self.service.collect(scopes=["nowhere"])

    def test_disabled_type_and_channel_are_filtered_and_reported(self):
        settings = copy.deepcopy(self.repo.settings())
        settings["channels"]["chan"]["types"]["B1"] = False
        settings["channels"]["risk"]["enabled"] = False
        result = self.service.collect(settings=settings)
        chan_ids = {message.security_id for message in result["messages"]
                    if message.channel == "chan"}
        self.assertNotIn("SH:603986", chan_ids)
        self.assertTrue(any(message.channel == "vpa" for message in result["messages"]))
        self.assertEqual(result["counts"]["filtered"], 1)
        risk = next(source for source in result["sources"] if source["source"] == "risk")
        self.assertEqual(risk["status"], "disabled")

    def test_severity_floor_filters_info_messages(self):
        settings = copy.deepcopy(self.repo.settings())
        settings["severity_min"] = "critical"
        result = self.service.collect(settings=settings)
        self.assertEqual({message.security_id for message in result["messages"]},
                         {"SH:600018", "SH:600377"})
        self.assertEqual(result["counts"]["filtered"], 3)

    def test_vpa_stale_scan_degrades_the_source_with_a_note(self):
        result = self.service.collect()
        vpa = next(source for source in result["sources"] if source["source"] == "vpa")
        self.assertEqual(vpa["status"], "degraded")
        self.assertEqual(vpa["as_of"], "2026-11-09")
        self.assertTrue(any("落后于最后交易日" in note for note in vpa["notes"]))
        vpa_messages = [m for m in result["messages"] if m.channel == "vpa"]
        self.assertEqual(len(vpa_messages), 2)  # 偏空判定 + 数据日看空事件
        self.assertTrue(all(message.as_of == "2026-11-09" for message in vpa_messages))

    def test_risk_messages_trigger_on_plan_and_threshold(self):
        self.inputs.closes["SH:600018"] = {"date": AS_OF, "close": 5.30}
        self.inputs.closes["SH:600377"] = {"date": AS_OF, "close": 11.80}
        result = self.service.collect()
        risk = [m for m in result["messages"] if m.channel == "risk"]
        plan_stop = next(m for m in risk if m.security_id == "SH:600018")
        threshold_stop = next(m for m in risk if m.security_id == "SH:600377")
        self.assertEqual(plan_stop.signal_type, "stop_loss")
        self.assertEqual(plan_stop.metrics["basis"], "plan")
        self.assertEqual(plan_stop.metrics["stop_price"], 5.39)
        self.assertEqual(threshold_stop.signal_type, "stop_loss")
        self.assertEqual(threshold_stop.metrics["basis"], "threshold")
        self.assertEqual(threshold_stop.metrics["stop_loss_pct"], 8.0)
        self.assertEqual(plan_stop.severity, "critical")

    def test_take_profit_uses_plan_target(self):
        self.inputs.closes["SH:600018"] = {"date": AS_OF, "close": 6.60}
        result = self.service.collect()
        take = [m for m in result["messages"]
                if m.channel == "risk" and m.signal_type == "take_profit"]
        self.assertEqual(len(take), 1)
        self.assertEqual(take[0].metrics["target_price"], 6.46)

    def test_other_scope_brings_funnel_and_market_vpa(self):
        settings = copy.deepcopy(self.repo.settings())
        settings["scopes"]["other"] = True
        result = self.service.collect(settings=settings)
        funnel = [m for m in result["messages"] if m.channel == "funnel"]
        self.assertEqual(len(funnel), 1)
        self.assertEqual(funnel[0].scope, "other")
        self.assertEqual(funnel[0].signal_type, "funnel_buy")
        self.assertEqual(funnel[0].link,
                         "/strategies/funnel/stocks/SH:603297?run=funnel-run-1")
        market_vpa = [m for m in result["messages"]
                      if m.channel == "vpa" and m.security_id == "SH:601899"]
        self.assertEqual(len(market_vpa), 1)
        self.assertEqual(market_vpa[0].scope, "other")

    def test_source_failure_does_not_block_other_sources(self):
        self.analyzer.analyze = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom"))
        result = self.service.collect()
        chan = next(source for source in result["sources"] if source["source"] == "chan")
        self.assertEqual(chan["status"], "failed")
        self.assertTrue(any("boom" in note for note in chan["notes"]))
        self.assertTrue(any(m.channel == "vpa" for m in result["messages"]))

    def test_missing_trade_date_raises_explicit_error(self):
        self.inputs.latest = None
        with self.assertRaises(SignalUnavailable):
            self.service.collect()

    def test_deliver_writes_once_and_records_receipt(self):
        first = self.service.deliver(trigger="schedule")
        second = self.service.deliver(trigger="schedule")
        self.assertEqual(first["counts"]["inserted"], 5)
        self.assertEqual(first["counts"]["updated"], 0)
        self.assertEqual(second["counts"]["inserted"], 0)
        self.assertEqual(second["counts"]["updated"], 5)
        self.assertEqual(len(self.repo.receipts), 2)
        self.assertEqual(self.repo.receipts[0]["trigger"], "schedule")
        self.assertEqual(first["status"], "partial", "VPA 数据日落后时整次投递标记部分完成")
        self.assertEqual(first["rule_version"], "signal_delivery_v1")

    def test_dry_run_never_writes_messages_or_receipts(self):
        receipt = self.service.deliver(trigger="manual", dry_run=True)
        self.assertTrue(receipt["dry_run"])
        self.assertEqual(self.repo.written, [])
        self.assertEqual(self.repo.receipts, [])
        self.assertEqual(len(receipt["items"]), 5)

    def test_settings_are_validated_before_collection(self):
        with self.assertRaises(ValueError):
            self.service.collect(settings={"channels": {"chan": {"params": {"lookback_bars": 999}}}})


if __name__ == "__main__":
    unittest.main()
