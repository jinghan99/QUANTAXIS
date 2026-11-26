"""VPA contract fixtures are constructed data, never real-market evidence."""
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
import numpy as np
import pandas as pd

from vpa import Adjustment, Evidence, InputUnavailable, RunContext, StockInput, VPAParameters, VPAStrategy
from vpa.features import prepare_bars

PARAMETERS = VPAParameters.load()
DAY = date(2026, 10, 30)
TZ = ZoneInfo("Asia/Shanghai")


def fixture(periods=140, slope=0.0, unit="shares"):
    """Synthetic business dates are explicit test sessions, not an A-share calendar."""
    days = tuple(day.date() for day in pd.bdate_range(end=DAY, periods=periods))
    context = RunContext(
        run_id="量价合约测试", environment="dev", strategy_id="vpa", code_version="fixture_v1",
        as_of_date=DAY, decision_time=datetime(2026, 10, 30, 16, tzinfo=TZ), trading_dates=days,
        calendar_evidence=Evidence("synthetic_test_sessions", "fixture_calendar_v1", DAY,
                                   datetime(2026, 1, 1, tzinfo=TZ)),
    )
    steps = np.arange(periods)
    close = 30 + slope * steps + 0.5 * np.sin(steps * 2 * np.pi / 10)
    volume = np.full(periods, 1000000.0)
    lots = unit == "100-share lots"
    frame = pd.DataFrame({"date": days, "security_id": "SZ:000001", "open": close - 0.1,
                          "high": close + 0.5, "low": close - 0.5, "close": close,
                          "volume": volume / 100 if lots else volume, "amount": close * volume})
    when = datetime(2026, 10, 30, 15, 5, tzinfo=TZ)
    stock = StockInput(
        security_id="SZ:000001", raw_bars=frame, qfq_bars=frame.assign(adj=1.0),
        raw_evidence=Evidence("contract_fixture", "raw_v1", DAY, when),
        qfq_evidence=Evidence("contract_fixture", "qfq_v1", DAY, when),
        actions_evidence=Evidence("contract_fixture", "actions_v1", DAY, when),
        adjustment=Adjustment("fixture_identity_qfq", DAY, "raw_v1", "actions_v1"),
        volume_unit=unit, amount_unit="CNY", price_unit="CNY", bars_complete=True,
        calendar_coverage_verified=True, volume_comparable=True, suspended=False,
    )
    return context, stock


def with_bar(stock, index=-1, **changes):
    raw = stock.raw_bars.copy(deep=True)
    position = raw.index[index]
    for key, value in changes.items():
        raw.loc[position, key] = value
    multiplier = 100 if stock.volume_unit == "100-share lots" else 1
    raw.loc[position, "amount"] = float(raw.loc[position, "close"]) * float(raw.loc[position, "volume"]) * multiplier
    return replace(stock, raw_bars=raw, qfq_bars=raw.assign(adj=1.0))


class ParameterTests(unittest.TestCase):
    def test_snapshot_is_explicit_immutable_and_hashed(self):
        p = VPAParameters.load()
        self.assertEqual(p.version, "vpa_v2")
        self.assertEqual(p.evaluation_horizons, (5, 10, 20))
        self.assertEqual(len(p.hash), 64)
        changed = p.snapshot
        changed["high_volume_ratio"] = 1.6
        self.assertEqual(p.high_volume_ratio, 1.5)
        self.assertNotEqual(VPAParameters.from_mapping(changed).hash, p.hash)

    def test_missing_unknown_nonfinite_and_inconsistent_parameters_rejected(self):
        base = PARAMETERS.snapshot
        variants = []
        missing = deepcopy(base)
        del missing["high_volume_ratio"]
        variants.append(missing)
        variants.append(dict(base, unknown=1))
        for changes in ({"normalization_window": True}, {"high_volume_ratio": float("nan")},
                        {"low_volume_ratio": 2.0}, {"ultra_volume_ratio": 1.1},
                        {"evaluation_horizons": [10, 5]}, {"minimum_bars": 20},
                        {"maximum_bars": 2001}, {"doji_wick_fraction": 0.5},
                        {"adjustment_relative_tolerance": 0.1}):
            variants.append(dict(base, **changes))
        for payload in variants:
            with self.subTest(payload=payload), self.assertRaises(InputUnavailable):
                VPAParameters.from_mapping(payload)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.context, self.stock = fixture()
        self.strategy = VPAStrategy(PARAMETERS)

    def assert_unavailable(self, stock=None, context=None, message=None):
        result = self.strategy.analyze(self.context if context is None else context,
                                       self.stock if stock is None else stock)
        self.assertEqual(result.status, "unavailable", result.to_dict())
        self.assertTrue(result.errors)
        self.assertFalse(result.events)
        self.assertFalse(result.outlook)
        if message:
            self.assertIn(message, result.errors[0])

    def test_valid_fixture_is_research_only_and_serializable(self):
        result = self.strategy.analyze(self.context, self.stock)
        self.assertIn(result.status, ("completed", "partial"))
        self.assertFalse(result.production_eligible)
        self.assertFalse(result.executable)
        probability = result.outlook["probability"]
        self.assertEqual(probability["model"], "base_rate")
        self.assertEqual(probability["predictive_status"], "no_validated_edge_base_rate")
        self.assertEqual(probability["edge"], 0.0)
        self.assertIsNone(result.outlook["expected_return"])
        forecasts = result.outlook["horizon_forecasts"]
        self.assertEqual(set(forecasts), {"5", "10", "20"})
        self.assertTrue(all(item["basis"] == "base_rate" for item in forecasts.values()))
        self.assertEqual(result.outlook["validation_status"], "no_validated_edge_base_rate")
        self.assertIn("量价合约测试", json.dumps(result.to_dict(), ensure_ascii=False, allow_nan=False))

    def test_missing_or_unverified_evidence_cannot_produce_outlook(self):
        for changes in ({"bars_complete": False}, {"calendar_coverage_verified": False},
                        {"volume_comparable": False}, {"suspended": True},
                        {"bars_complete": "true"}, {"raw_evidence": None}):
            with self.subTest(changes=changes):
                self.assert_unavailable(replace(self.stock, **changes))

    def test_market_identity_and_source_are_explicit(self):
        for identity in ("000001", "SH:000001", "BJ:830799", "HK:000001"):
            self.assert_unavailable(replace(self.stock, security_id=identity))
        changed = replace(self.stock.qfq_evidence, source="other_source")
        self.assert_unavailable(replace(self.stock, qfq_evidence=changed), message="mixed")

    def test_evidence_after_decision_and_stale_coverage_rejected(self):
        for label in ("raw_evidence", "qfq_evidence", "actions_evidence"):
            evidence = getattr(self.stock, label)
            future = replace(evidence, available_at=self.context.decision_time + timedelta(seconds=1))
            self.assert_unavailable(replace(self.stock, **{label: future}), message="not available")
            stale = replace(evidence, observed_through=DAY - timedelta(days=1))
            self.assert_unavailable(replace(self.stock, **{label: stale}), message="coverage")

    def test_naive_preclose_and_unsupported_environments_rejected(self):
        for changes in ({"decision_time": datetime(2026, 10, 30, 14, 59, tzinfo=TZ)},
                        {"decision_time": datetime(2026, 10, 30, 16)},
                        {"environment": "prod"}, {"strategy_id": "other"},
                        {"code_version": ""}, {"trading_dates": self.context.trading_dates[::-1]}):
            self.assert_unavailable(context=replace(self.context, **changes))
        early = replace(self.stock.raw_evidence, available_at=datetime(2026, 10, 30, 14, 59, tzinfo=TZ))
        self.assert_unavailable(replace(self.stock, raw_evidence=early), message="closing bar")

    def test_calendar_and_bar_coverage_not_guessed(self):
        variants = [self.stock.raw_bars.iloc[:-1], self.stock.raw_bars.drop(index=40),
                    self.stock.raw_bars.iloc[::-1], self.stock.raw_bars.tail(119),
                    pd.concat([self.stock.raw_bars, self.stock.raw_bars.tail(1)])]
        for raw in variants:
            with self.subTest(length=len(raw)):
                self.assert_unavailable(replace(self.stock, raw_bars=raw))
        raw = self.stock.raw_bars.copy()
        raw.loc[0, "security_id"] = "SH:600000"
        self.assert_unavailable(replace(self.stock, raw_bars=raw))

    def test_ohlc_numeric_date_and_unit_failures_are_exposed(self):
        for column, value in (("high", 1.0), ("open", 0), ("close", np.nan),
                              ("volume", 0), ("volume", -1), ("amount", 0)):
            raw = self.stock.raw_bars.copy()
            raw.loc[raw.index[-1], column] = value
            with self.subTest(column=column, value=value):
                self.assert_unavailable(replace(self.stock, raw_bars=raw))
        for column, values in (("date", self.stock.raw_bars["date"].astype(str)),
                               ("close", self.stock.raw_bars["close"].astype(str)),
                               ("volume", pd.Series([True] * len(self.stock.raw_bars)))):
            raw = self.stock.raw_bars.copy()
            raw[column] = values
            self.assert_unavailable(replace(self.stock, raw_bars=raw))
        for changes in ({"volume_unit": "lots"}, {"amount_unit": "万元"}, {"price_unit": "USD"}):
            self.assert_unavailable(replace(self.stock, **changes))

    def test_explicit_lot_conversion_and_turnover_crosscheck(self):
        context, lots = fixture(unit="100-share lots")
        shares = prepare_bars(self.context, self.stock, PARAMETERS)
        converted = prepare_bars(context, lots, PARAMETERS)
        pd.testing.assert_frame_equal(shares, converted)
        self.assert_unavailable(replace(lots, volume_unit="shares"), message="verify declared units")

    def test_qfq_binding_factor_and_original_volume_checked(self):
        for changes in ({"anchor": DAY - timedelta(days=1)}, {"method": ""},
                        {"raw_version": "wrong"}, {"actions_version": "wrong"}):
            self.assert_unavailable(replace(self.stock, adjustment=replace(self.stock.adjustment, **changes)))
        for column, value in (("adj", 0.5), ("adj", np.nan), ("open", 10.0),
                              ("volume", 500000.0), ("amount", 10000000.0)):
            frame = self.stock.qfq_bars.copy()
            frame.loc[frame.index[-1], column] = value
            self.assert_unavailable(replace(self.stock, qfq_bars=frame))
        self.assert_unavailable(replace(self.stock, qfq_bars=self.stock.qfq_bars.drop(columns="adj")))

    def test_valid_nonidentity_qfq_keeps_original_traded_volume(self):
        adjusted = self.stock.qfq_bars.copy()
        factors = np.linspace(0.8, 1.0, len(adjusted))
        for column in ("open", "high", "low", "close"):
            adjusted[column] *= factors
        adjusted["adj"] = factors
        prepared = prepare_bars(self.context, replace(self.stock, qfq_bars=adjusted), PARAMETERS)
        np.testing.assert_array_equal(prepared["volume"], self.stock.raw_bars["volume"])
        self.assertAlmostEqual(prepared.iloc[0]["close"], self.stock.raw_bars.iloc[0]["close"] * 0.8)


if __name__ == "__main__":
    unittest.main()
