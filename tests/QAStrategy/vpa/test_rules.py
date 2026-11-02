"""Known-boundary rules and state-machine tests, not trading-performance tests."""
from datetime import timedelta
import unittest

import pandas as pd

from tests.QAData.vpa.test_contract import DAY, PARAMETERS
from vpa.rules import advance_events, observe_events, summarize_outlook


def row(day=DAY, opening=10.0, high=12.2, low=9.8, close=12.0,
        previous_close=9.9, relative_volume=1.5):
    span = high - low
    return pd.Series({
        "date": day, "security_id": "SZ:000001", "open": opening, "high": high,
        "low": low, "close": close, "previous_close": previous_close,
        "relative_volume": relative_volume, "relative_spread": span,
        "relative_body": abs(close - opening), "body_fraction": abs(close - opening) / span,
        "upper_wick_fraction": (high - max(opening, close)) / span,
        "lower_wick_fraction": (min(opening, close) - low) / span,
        "close_location": (close - low) / span, "single_price_bar": False,
    })


def structure(trend="range", support=None, resistance=None):
    return {"trend": trend, "support": support, "resistance": resistance,
            "consolidating": False}


def zone(low, high):
    return {"low": low, "high": high, "center": (low + high) / 2,
            "touches": 2, "known_since": DAY - timedelta(days=5)}


def reversal():
    candle = row(opening=10.6, high=11.0, low=9.0, close=10.8,
                 previous_close=10.5, relative_volume=1.5)
    context = structure("down", support=zone(8.9, 9.5))
    events = observe_events(candle, context, 50, PARAMETERS, [])
    return next(event for event in events if event.kind == "stopping_volume_bullish_candidate")


class ObservationTests(unittest.TestCase):
    def test_volume_threshold_is_inclusive_and_direction_requires_price_result(self):
        context = structure("up")
        events = observe_events(row(), context, 50, PARAMETERS, [])
        self.assertIn("upward_price_volume_confirmation", [event.kind for event in events])
        events = observe_events(row(relative_volume=1.5 - 1e-8), context, 50, PARAMETERS, [])
        self.assertNotIn("upward_price_volume_confirmation", [event.kind for event in events])
        weak = row(opening=10.0, high=10.4, low=9.8, close=10.1, relative_volume=3.0)
        events = observe_events(weak, context, 50, PARAMETERS, [])
        self.assertTrue(any(event.kind == "effort_without_progress" for event in events))
        self.assertFalse(any(event.direction == "bearish" for event in events))

    def test_downward_confirmation_is_symmetric(self):
        candle = row(opening=12.0, high=12.2, low=9.8, close=10.0, previous_close=12.1)
        events = observe_events(candle, structure("down"), 50, PARAMETERS, [])
        self.assertIn("downward_price_volume_confirmation", [event.kind for event in events])

    def test_low_volume_expansion_is_an_anomaly_not_an_automatic_reversal(self):
        candle = row(relative_volume=0.7)
        events = observe_events(candle, structure("up"), 50, PARAMETERS, [])
        self.assertEqual([event.kind for event in events], ["low_volume_expansion"])
        self.assertEqual(events[0].direction, "neutral")

    def test_hammer_needs_context_and_zone_for_directional_reversal(self):
        candle = row(opening=10.6, high=11.0, low=9.0, close=10.8, previous_close=10.5)
        for context in (structure("down"), structure("up", support=zone(8.9, 9.5))):
            events = observe_events(candle, context, 50, PARAMETERS, [])
            self.assertIn("lower_wick_rejection", [event.kind for event in events])
            self.assertFalse(any(event.direction == "bullish" for event in events))
        event = reversal()
        self.assertEqual(event.status, "pending")
        self.assertIsNone(event.confirmed_on)
        self.assertEqual(event.confirm_above, 11.0)
        self.assertEqual(event.invalidate_below, 9.0)

    def test_upper_rejection_in_uptrend_is_pending_bearish_candidate(self):
        candle = row(opening=10.4, high=12.0, low=10.0, close=10.2, previous_close=10.5)
        events = observe_events(candle, structure("up", resistance=zone(11.5, 12.0)), 50, PARAMETERS, [])
        event = next(event for event in events if event.kind == "stopping_volume_bearish_candidate")
        self.assertEqual(event.status, "pending")
        self.assertEqual(event.confirm_below, 10.0)
        self.assertEqual(event.invalidate_above, 12.0)

    def test_extreme_volume_is_still_only_a_climax_candidate(self):
        candle = row(opening=9.5, high=11.0, low=9.0, close=10.8,
                     previous_close=10.5, relative_volume=2.5)
        events = observe_events(candle, structure("down", support=zone(8.9, 9.5)), 50, PARAMETERS, [])
        event = next(event for event in events if event.kind == "downtrend_climax_candidate")
        self.assertEqual(event.status, "pending")
        self.assertIsNone(event.confirmed_on)

    def test_long_legged_doji_is_indecision(self):
        candle = row(opening=10.5, high=12.0, low=9.0, close=10.5)
        events = observe_events(candle, structure("range"), 50, PARAMETERS, [])
        event = next(event for event in events if event.kind == "high_volume_long_legged_doji")
        self.assertEqual(event.direction, "neutral")

    def test_breakout_uses_preexisting_boundary_and_requires_volume(self):
        context = structure("range", resistance=zone(10.5, 11.0))
        events = observe_events(row(previous_close=10.9), context, 50, PARAMETERS, [])
        event = next(event for event in events if event.kind == "upward_breakout")
        self.assertEqual(event.confirm_above, 11.0)
        self.assertEqual(event.invalidate_below, 10.5)
        self.assertEqual(event.status, "pending")
        events = observe_events(row(previous_close=10.9, relative_volume=0.7), context, 50, PARAMETERS, [])
        self.assertFalse(any(event.kind == "upward_breakout" for event in events))


class StateTests(unittest.TestCase):
    def test_confirmation_is_subsequent_strict_and_timestamped(self):
        event = reversal()
        advance_events([event], row(close=12.0), 50, PARAMETERS)
        self.assertEqual(event.status, "pending")
        advance_events([event], row(day=DAY + timedelta(days=1), close=11.0), 51, PARAMETERS)
        self.assertEqual(event.status, "pending")
        advance_events([event], row(day=DAY + timedelta(days=2), close=11.1), 52, PARAMETERS)
        self.assertEqual(event.status, "confirmed")
        self.assertEqual(event.observed_on, DAY)
        self.assertEqual(event.confirmed_on, DAY + timedelta(days=2))
        self.assertEqual(event.transitions[-1], {"on": (DAY + timedelta(days=2)).isoformat(), "status": "confirmed"})

    def test_close_invalidation_preserves_prior_confirmation_history(self):
        event = reversal()
        advance_events([event], row(day=DAY + timedelta(days=1), close=11.1), 51, PARAMETERS)
        advance_events([event], row(day=DAY + timedelta(days=2), close=8.9), 52, PARAMETERS)
        self.assertEqual(event.status, "failed")
        self.assertEqual(event.confirmed_on, DAY + timedelta(days=1))
        self.assertEqual([item["status"] for item in event.transitions], ["pending", "confirmed", "failed"])

    def test_unconfirmed_candidate_expires_at_last_allowed_bar(self):
        event = reversal()
        for offset in range(1, PARAMETERS.confirmation_bars):
            advance_events([event], row(day=DAY + timedelta(days=offset), close=10.0), 50 + offset, PARAMETERS)
            self.assertEqual(event.status, "pending")
        last = PARAMETERS.confirmation_bars
        advance_events([event], row(day=DAY + timedelta(days=last), close=10.0), 50 + last, PARAMETERS)
        self.assertEqual(event.status, "expired")
        advance_events([event], row(day=DAY + timedelta(days=last + 1), close=12.0), 51 + last, PARAMETERS)
        self.assertEqual(event.status, "expired")

    def test_low_volume_supply_test_requires_already_confirmed_parent(self):
        context = structure("range", resistance=zone(10.0, 10.4))
        parent = next(event for event in observe_events(row(previous_close=10.3), context, 50, PARAMETERS, [])
                      if event.kind == "upward_breakout")
        candle = row(day=DAY + timedelta(days=2), opening=10.5, high=10.8, low=10.2,
                     close=10.6, previous_close=10.7, relative_volume=0.7)
        self.assertFalse(any(event.kind == "supply_test" for event in
                             observe_events(candle, context, 52, PARAMETERS, [parent])))
        advance_events([parent], row(day=DAY + timedelta(days=1), close=12.1), 51, PARAMETERS)
        tests = observe_events(candle, context, 52, PARAMETERS, [parent])
        test = next(event for event in tests if event.kind == "supply_test")
        self.assertEqual(test.status, "pending")
        self.assertEqual(test.evidence["parent_event_id"], parent.event_id)
        repeat = observe_events(candle, context, 52, PARAMETERS, [parent, test])
        self.assertFalse(any(event.kind == "supply_test" for event in repeat))
        advance_events([test], row(day=DAY + timedelta(days=3), close=10.9), 53, PARAMETERS)
        self.assertEqual(test.status, "confirmed")

    def test_bearish_demand_test_is_symmetric(self):
        context = structure("range", support=zone(10.5, 10.9))
        first = row(opening=12.0, high=12.2, low=9.8, close=10.0, previous_close=11.0)
        parent = next(event for event in observe_events(first, context, 50, PARAMETERS, [])
                      if event.kind == "downward_breakout")
        advance_events([parent], row(day=DAY + timedelta(days=1), close=10.2), 51, PARAMETERS)
        candle = row(day=DAY + timedelta(days=2), opening=10.5, high=10.8, low=10.2,
                     close=10.4, previous_close=10.2, relative_volume=0.7)
        events = observe_events(candle, context, 52, PARAMETERS, [parent])
        test = next(event for event in events if event.kind == "demand_test")
        advance_events([test], row(day=DAY + timedelta(days=3), close=10.1), 53, PARAMETERS)
        self.assertEqual(test.status, "confirmed")


class OutlookTests(unittest.TestCase):
    def test_conflicting_directions_remain_visible_without_probability(self):
        up = observe_events(row(), structure("up"), 50, PARAMETERS, [])
        down = observe_events(row(opening=12.0, high=12.2, low=9.8, close=10.0, previous_close=12.1),
                              structure("down"), 50, PARAMETERS, [])
        outlook = summarize_outlook(up + down, structure(), row(), DAY, PARAMETERS)
        self.assertEqual(outlook["bias"], "undetermined")
        self.assertEqual(outlook["evidence_strength"], "conflicting")
        self.assertTrue(outlook["bullish_evidence"])
        self.assertTrue(outlook["bearish_evidence"])
        self.assertIsNone(outlook["probability"])

    def test_missing_zone_does_not_generate_a_price_target(self):
        outlook = summarize_outlook([], structure(), row(), DAY, PARAMETERS)
        self.assertEqual(outlook["bias"], "undetermined")
        self.assertTrue(all(item["status"] == "unavailable" for item in outlook["scenarios"].values()))
        self.assertIsNone(outlook["expected_return"])


if __name__ == "__main__":
    unittest.main()
