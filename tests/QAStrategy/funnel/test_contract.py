"""Pure core contracts; constructed fixtures are not market validation."""
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import unittest
import pandas as pd
from .support import PARAMETERS, DAY, TZ, ROOT, INDICATORS, FunnelScanner, context, market, stock, evidence

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.scanner = FunnelScanner(PARAMETERS, indicators=INDICATORS)

    def test_evidence_complete_fixture_is_research_only(self):
        result = self.scanner.run(context(), market(), [stock()])
        self.assertEqual(result.status, 'completed')
        candidate = result.candidates[0]
        self.assertEqual(candidate.status, 'evaluated')
        self.assertEqual(set(candidate.scores), {'macro', 'sector', 'fundamental', 'technical',
                                               'total', 'probability', 'execution', 'final_rank', 'potential'})
        self.assertFalse(result.production_eligible)
        self.assertFalse(candidate.production_eligible)
        self.assertFalse(candidate.details['executable_price_plan'])
        json.dumps(result.to_dict(), allow_nan=False, ensure_ascii=False)

    def test_empty_universe_and_missing_market_are_not_success(self):
        for inputs in ((market(), []), (None, [stock()])):
            with self.subTest(inputs=inputs[0]):
                result = self.scanner.run(context(), *inputs)
                self.assertEqual(result.status, 'unavailable')
                self.assertTrue(result.errors)

    def test_missing_required_factors_cannot_mint_buy(self):
        for key in ('sector_input', 'fundamental', 'probability', 'overlay'):
            with self.subTest(key=key):
                result = self.scanner.run(context(), market(), [stock(**{key: None})])
                self.assertEqual(result.status, 'unavailable')
                self.assertEqual(result.candidates[0].signal, 'skip')
                self.assertTrue(result.candidates[0].reasons)

    def test_bar_identity_date_unit_and_ohlc_guards(self):
        base = stock()
        invalid = []
        for column, value in [('security_id', 'SZ:000001'), ('high', 1), ('close', float('nan')),
                               ('volume', -1), ('amount', 50000.0)]:
            frame = base.qfq_bars.copy()
            frame.loc[frame.index[-1], column] = value
            invalid.append(replace(base, qfq_bars=frame))
        invalid.extend([replace(base, qfq_bars=base.qfq_bars.iloc[:-1]),
                        replace(base, qfq_bars=base.qfq_bars.drop(index=40)),
                        replace(base, qfq_bars=pd.concat([base.qfq_bars, base.qfq_bars.tail(1)])),
                        replace(base, qfq_bars=base.qfq_bars.iloc[::-1]),
                        replace(base, qfq_bars=base.qfq_bars.tail(199)),
                        replace(base, adjustment_anchor=DAY + timedelta(days=1)),
                        replace(base, volume_unit='hands')])
        for item in invalid:
            with self.subTest(fields=item.volume_unit, bars=len(item.qfq_bars)):
                result = self.scanner.run(context(), market(), [item])
                self.assertEqual(result.status, 'unavailable')
                self.assertEqual(result.candidates[0].signal, 'skip')

    def test_pit_available_time_and_model_binding(self):
        base = stock()
        future = replace(evidence(), available_at=context().decision_time + timedelta(seconds=1))
        invalid = [replace(base, raw_evidence=future),
                   replace(base, sector_input=replace(base.sector_input, membership_evidence=evidence(DAY + timedelta(days=1)))),
                   replace(base, fundamental=replace(base.fundamental, evidence=future)),
                   replace(base, probability=replace(base.probability, parameter_hash='other')),
                   replace(base, probability=replace(base.probability, training_end_date=DAY))]
        for item in invalid:
            with self.subTest(item=item.security_id):
                self.assertEqual(self.scanner.run(context(), market(), [item]).status, 'unavailable')

    def test_preclose_and_naive_times_rejected(self):
        for when in (datetime(2026, 10, 30, 14, 59, tzinfo=TZ), datetime(2026, 10, 30, 16)):
            self.assertEqual(self.scanner.run(context(decision_time=when), market(), [stock()]).status, 'unavailable')

    def test_proxy_and_stale_data_rejected(self):
        base = stock()
        proxy = replace(evidence(), source='member_proxy_flow')
        stale = evidence(DAY - timedelta(days=1))
        for facts in (replace(base.sector_input, evidence=proxy), replace(base.sector_input, evidence=stale)):
            result = self.scanner.run(context(), market(), [replace(base, sector_input=facts)])
            self.assertEqual(result.candidates[0].signal, 'skip')
            self.assertEqual(result.status, 'unavailable')

    def test_membership_snapshot_has_bounded_staleness(self):
        base = stock()
        recent = replace(base, sector_input=replace(
            base.sector_input, membership_evidence=evidence(DAY - timedelta(days=3))))
        result = self.scanner.run(context(), market(), [recent])
        self.assertNotEqual(result.status, 'unavailable')
        old = replace(base, sector_input=replace(
            base.sector_input, membership_evidence=evidence(DAY - timedelta(days=8))))
        result = self.scanner.run(context(), market(), [old])
        self.assertEqual(result.status, 'unavailable')
        self.assertEqual(result.candidates[0].signal, 'skip')

    def test_source_technical_window_100_is_explicit_parity_mode(self):
        scanner = FunnelScanner(PARAMETERS, indicators=INDICATORS,
                                technical_window=100, technical_minimum_bars=30)
        result = scanner.run(context(), market(), [stock()])
        self.assertIn(result.status, ('completed', 'partial'))
        self.assertTrue(result.candidates[0].scores)
        details = result.candidates[0].details['technical']
        self.assertNotIn('price_to_ma200', details)

    def test_neutral_profile_matches_source_mixed_mode(self):
        scanner = FunnelScanner(PARAMETERS, indicators=INDICATORS,
                                technical_window=100, technical_minimum_bars=30,
                                profile_mode='neutral')
        result = scanner.run(context(), market(), [stock()])
        self.assertIn(result.status, ('completed', 'partial'))
        candidate = result.candidates[0]
        self.assertEqual(candidate.profile_type, 'mixed')
        self.assertEqual(candidate.details['profile']['w_trend'], 0.5)

    def test_duplicates_fail_before_scoring(self):
        self.assertEqual(self.scanner.run(context(), market(), [stock(), stock()]).status, 'unavailable')

    def test_fail_closed_market_coverage(self):
        for value in (market(sector_coverage=0), market(sector_sample_count=0), market(sector_gate_active=False)):
            self.assertEqual(self.scanner.run(context(), value, [stock()]).status, 'unavailable')

    def test_redlines_do_not_generate_candidates(self):
        for changes in ({'is_st': True}, {'suspended': True}):
            candidate = self.scanner.run(context(), market(), [stock(**changes)]).candidates[0]
            self.assertEqual(candidate.signal, 'skip')
            self.assertIn('red_line', candidate.reasons[0])
        candidate = self.scanner.run(context(budget_yuan=Decimal('10')), market(), [stock()]).candidates[0]
        self.assertEqual(candidate.signal, 'skip')

    def test_partial_is_distinct_from_empty_success(self):
        result = self.scanner.run(context(), market(), [stock(), stock('SZ:000001', probability=None)])
        self.assertEqual(result.status, 'partial')
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(sum(item.status == 'unavailable' for item in result.candidates), 1)

    def test_cancellation_does_not_admit_partial_candidates(self):
        result = self.scanner.run(context(), market(), [stock()], cancelled=lambda: True)
        self.assertEqual(result.status, 'cancelled')
        self.assertFalse(any(c.capacity_pass for c in result.candidates))

    def test_repeated_runs_are_deterministic_and_leave_input_unchanged(self):
        item = stock()
        original = item.qfq_bars.copy(deep=True)
        one = self.scanner.run(context(), market(), [item]).to_dict()
        two = self.scanner.run(context(), market(), [item]).to_dict()
        self.assertEqual(one, two)
        pd.testing.assert_frame_equal(item.qfq_bars, original)

    def test_offline_import_does_not_load_parent_application_or_drivers(self):
        executable = Path(sys.executable)
        packages = str(executable.parent / 'Lib/site-packages' if sys.platform == 'win32'
                       else executable.parent.parent / 'lib' /
                       f'python{sys.version_info.major}.{sys.version_info.minor}/site-packages')
        code = "import sys;sys.path[:0]=" + repr([str(ROOT), packages]) + ";from run._funnel_packages import load_funnel_packages;load_funnel_packages(('QAStrategy','QAIndicator'));print([x for x in ('QUANTAXIS','pymongo','motor','requests','qaenv') if x in sys.modules])"
        child = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', code], capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(child.stdout.strip(), '[]')

if __name__ == '__main__':
    unittest.main()
