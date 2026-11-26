"""Integration of the pure VPA core, provenance, causality and import isolation."""
import ast
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
import pandas as pd

from tests.QAData.vpa.test_contract import DAY, PARAMETERS, fixture, with_bar
from vpa import VPAStrategy


ROOT = Path(__file__).resolve().parents[3]


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.context, self.stock = fixture()
        self.strategy = VPAStrategy(PARAMETERS)

    def test_repeatability_input_immutability_and_complete_provenance(self):
        raw = self.stock.raw_bars.copy(deep=True)
        adjusted = self.stock.qfq_bars.copy(deep=True)
        one = self.strategy.analyze(self.context, self.stock).to_dict()
        two = self.strategy.analyze(self.context, self.stock).to_dict()
        self.assertEqual(one, two)
        pd.testing.assert_frame_equal(self.stock.raw_bars, raw)
        pd.testing.assert_frame_equal(self.stock.qfq_bars, adjusted)
        for key in ("code_version", "decision_time", "calendar_evidence", "raw_evidence",
                    "qfq_evidence", "actions_evidence", "adjustment", "date_window"):
            self.assertIn(key, one["metadata"])
        self.assertEqual(one["parameter_hash"], PARAMETERS.hash)
        self.assertFalse(one["executable"])

    def test_appended_extreme_future_data_cannot_change_asof_result(self):
        expected = self.strategy.analyze(self.context, self.stock).to_dict()
        future = self.stock.raw_bars.tail(1).copy()
        future["date"] = DAY + timedelta(days=3)
        future["open"] = 10000.0
        future["close"] = 12000.0
        future["high"] = 15000.0
        future["low"] = 1000.0
        future["volume"] = 1000000000.0
        future["amount"] = 12000000000000.0
        changed = replace(self.stock, raw_bars=pd.concat([self.stock.raw_bars, future], ignore_index=True),
                          qfq_bars=pd.concat([self.stock.qfq_bars, future.assign(adj=1.0)], ignore_index=True))
        self.assertEqual(self.strategy.analyze(self.context, changed).to_dict(), expected)

    def test_unusable_future_values_do_not_pollute_past_numeric_dtypes(self):
        expected = self.strategy.analyze(self.context, self.stock).to_dict()
        future = pd.DataFrame({key: ["future_not_consumed"] for key in self.stock.raw_bars.columns})
        future["date"] = DAY + timedelta(days=3)
        changed = replace(self.stock, raw_bars=pd.concat([self.stock.raw_bars, future], ignore_index=True),
                          qfq_bars=pd.concat([self.stock.qfq_bars, future.assign(adj="unused")], ignore_index=True))
        self.assertEqual(self.strategy.analyze(self.context, changed).to_dict(), expected)

    def test_same_shares_and_explicit_lots_have_same_economic_signal(self):
        context, lots = fixture(unit="100-share lots")
        shares_result = self.strategy.analyze(self.context, self.stock)
        lots_result = self.strategy.analyze(context, lots)
        self.assertEqual(shares_result.features, lots_result.features)
        self.assertEqual(shares_result.outlook, lots_result.outlook)
        self.assertEqual([event.kind for event in shares_result.events], [event.kind for event in lots_result.events])

    def test_price_volume_evidence_produces_conditional_bullish_outlook(self):
        stock = with_bar(self.stock, open=30.0, high=33.0, low=29.0, close=32.0, volume=1500000.0)
        result = self.strategy.analyze(self.context, stock)
        self.assertIn(result.status, ("completed", "partial"))
        self.assertEqual(result.outlook["bias"], "bullish")
        self.assertTrue(result.outlook["bullish_evidence"])
        self.assertEqual(result.outlook["probability"]["model"], "base_rate")
        self.assertEqual(result.outlook["probability"]["predictive_status"],
                         "no_validated_edge_base_rate")
        self.assertFalse(result.executable)
        for event in result.events:
            if event.confirmed_on is not None:
                self.assertGreater(event.confirmed_on, event.observed_on)
            self.assertLessEqual(event.observed_on, DAY)
        json.dumps(result.to_dict(), allow_nan=False)

    def test_no_pivots_returns_partial_instead_of_invented_levels(self):
        frame = self.stock.raw_bars.copy()
        close = np.linspace(20.0, 30.0, len(frame))
        frame["open"], frame["close"] = close - 0.1, close
        frame["high"], frame["low"] = close + 0.5, close - 0.5
        frame["amount"] = frame["close"] * frame["volume"]
        stock = replace(self.stock, raw_bars=frame, qfq_bars=frame.assign(adj=1.0))
        result = self.strategy.analyze(self.context, stock)
        self.assertEqual(result.status, "partial")
        self.assertIsNone(result.structure["support"])
        self.assertIsNone(result.structure["resistance"])
        self.assertEqual(result.outlook["bias"], "undetermined")
        self.assertEqual(result.metadata["unavailable_components"], ["support", "resistance"])

    def test_single_price_bar_has_explicit_missing_shapes_and_no_direction(self):
        price = float(self.stock.raw_bars.iloc[-1].close)
        stock = with_bar(self.stock, open=price, high=price, low=price, close=price)
        result = self.strategy.analyze(self.context, stock)
        self.assertIn(result.status, ("completed", "partial"))
        self.assertIsNone(result.features["body_fraction"])
        self.assertIsNone(result.features["close_location"])
        self.assertEqual(result.outlook["bias"], "undetermined")
        self.assertEqual(result.metadata["risk_flags"], ["single_price_bar"])
        json.dumps(result.to_dict(), allow_nan=False)

    def test_zero_historical_range_baseline_is_unavailable(self):
        frame = self.stock.raw_bars.copy()
        for key in ("open", "high", "low", "close"):
            frame[key] = 30.0
        frame["amount"] = frame["volume"] * 30.0
        stock = replace(self.stock, raw_bars=frame, qfq_bars=frame.assign(adj=1.0))
        result = self.strategy.analyze(self.context, stock)
        self.assertEqual(result.status, "unavailable")
        self.assertIn("baselines unavailable", result.errors[0])
        self.assertFalse(result.events)

    def test_source_manifest_has_real_file_identity_and_covers_every_rule_reference(self):
        manifest = json.loads((ROOT / "QUANTAXIS/QAStrategy/vpa/source_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["source"]["sha256"], "e9dbe5a8dc5b38ff757541c39c93fc64996069c1b351bb0dccb18b3d279a56d7")
        self.assertEqual(manifest["numeric_thresholds"], "engineering_hypotheses_not_book_formulas")
        stock = with_bar(self.stock, open=30.0, high=33.0, low=29.0, close=32.0, volume=1500000.0)
        for event in self.strategy.analyze(self.context, stock).events:
            self.assertIn(event.reference, manifest["rule_sources"])


class ImportTests(unittest.TestCase):
    def test_isolated_import_has_no_application_driver_network_or_write_side_effects(self):
        executable = Path(sys.executable)
        packages = (executable.parent / 'Lib/site-packages' if sys.platform == 'win32'
                    else executable.parent.parent / 'lib' /
                    f'python{sys.version_info.major}.{sys.version_info.minor}/site-packages')
        paths = [str(packages), str(ROOT / 'QUANTAXIS/QAStrategy')]
        code = f"""
import json, pathlib, sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path[:0] = {paths!r}
def audit(event, args):
    if event.startswith('socket.') or event in ('os.mkdir', 'os.remove', 'os.rename', 'subprocess.Popen'):
        raise RuntimeError('unexpected_side_effect:' + event)
    if event == 'open':
        mode, flags = args[1], args[2]
        if (isinstance(mode, str) and any(x in mode for x in 'wax+')) or (isinstance(flags, int) and flags & 3):
            raise RuntimeError('unexpected_write')
sys.addaudithook(audit)
import vpa
print(json.dumps([x for x in ('QUANTAXIS', 'pymongo', 'motor', 'requests', 'qaenv') if x in sys.modules]))
"""
        child = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", code],
                               cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(child.stdout.strip(), "[]")

    def test_source_dependencies_stay_inside_offline_core(self):
        forbidden = {"QUANTAXIS", "pymongo", "motor", "requests", "socket", "subprocess", "qaenv"}
        for path in (ROOT / "QUANTAXIS/QAStrategy/vpa").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [item.name.split(".")[0] for item in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                self.assertFalse(set(names) & forbidden, f"{path}: {names}")


if __name__ == "__main__":
    unittest.main()
