"""Read-only checks against a saved real research scan evidence bundle."""
import json
from pathlib import Path
import unittest

from run._funnel_packages import component, load_funnel_packages

QUALITY = component(load_funnel_packages(('QAStrategy',)), 'QAStrategy', 'result_quality')
ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / 'samples/funnel/funnel-source-pg-2026-10-30-20261102221954/result.json'
EVIDENCE_1102 = ROOT / 'samples/funnel/funnel-source-pg-2026-11-02-20261102225952/result.json'
PARITY_1102 = ROOT / 'samples/funnel/funnel-source-pg-2026-11-02-20261102225952/parity.md'
EVIDENCE_MONGO = ROOT / 'samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v1/result.json'
EVIDENCE_FULL = ROOT / 'samples/funnel/funnel-source-pg-2026-11-02-20261103075148/result.json'
PARITY_FULL = ROOT / 'samples/funnel/funnel-source-pg-2026-11-02-20261103075148/parity.md'
PARAMS_561 = ROOT / 'QUANTAXIS/QAStrategy/funnel/parameters_source_scan_561.json'
EVIDENCE_V4 = ROOT / 'samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v4/result.json'
PARAMETERS = ROOT / 'QUANTAXIS/QAStrategy/funnel/parameters_v1.json'


@unittest.skipUnless(EVIDENCE.is_file(), 'saved real scan evidence not present')
class RealScanEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(EVIDENCE.read_text(encoding='utf-8'))

    def test_quality_and_status(self):
        self.assertEqual(QUALITY.validate_scan_payload(self.payload), [])
        self.assertIn(self.payload['status'], ('completed', 'partial'))
        self.assertFalse(self.payload['production_eligible'])
        self.assertEqual(self.payload['result']['status'], self.payload['status'])

    def test_parameter_binding_and_counts(self):
        current = json.loads(PARAMETERS.read_text(encoding='utf-8'))
        self.assertEqual(self.payload['parameter_hash'], current['effective_parameter_hash'])
        report = self.payload['input_report']
        self.assertEqual(len(self.payload['result']['candidates']), report['loaded'])
        self.assertGreaterEqual(report['loaded'], 50)
        self.assertEqual(report['calendar_last'], '2026-10-30')

    def test_watch_candidates_have_complete_scores(self):
        watches = [c for c in self.payload['result']['candidates'] if c['signal'] == 'watch']
        self.assertGreaterEqual(len(watches), 1)
        for candidate in watches:
            for key in ('total', 'macro', 'sector', 'fundamental', 'technical',
                        'probability', 'potential', 'final_rank'):
                self.assertIn(key, candidate['scores'])
                self.assertIsInstance(candidate['scores'][key], (int, float))
            self.assertTrue(candidate['reasons'])

    def test_evidence_timestamps_are_not_future(self):
        decision = self.payload['decision_time']
        for candidate in self.payload['result']['candidates']:
            for item in (candidate.get('details', {}).get('evidence') or {}).values():
                if item.get('available_at'):
                    self.assertLessEqual(item['available_at'], decision)


if __name__ == '__main__':
    unittest.main()


@unittest.skipUnless(EVIDENCE_1102.is_file(), 'saved 11-02 scan evidence not present')
class RealScan1102EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(EVIDENCE_1102.read_text(encoding='utf-8'))

    def test_quality_status_and_membership_date(self):
        self.assertEqual(QUALITY.validate_scan_payload(self.payload), [])
        self.assertEqual(self.payload['as_of_date'], '2026-11-02')
        self.assertEqual(self.payload['status'], 'partial')
        self.assertEqual(self.payload['input_report']['membership_date'], '2026-10-30')
        self.assertEqual(len(self.payload['result']['candidates']),
                         self.payload['input_report']['loaded'])

    def test_parameter_binding_and_watch_candidates(self):
        current = json.loads(PARAMETERS.read_text(encoding='utf-8'))
        self.assertEqual(self.payload['parameter_hash'], current['effective_parameter_hash'])
        watches = [c for c in self.payload['result']['candidates'] if c['signal'] == 'watch']
        self.assertGreaterEqual(len(watches), 1)
        for candidate in watches:
            for key in ('total', 'macro', 'sector', 'fundamental', 'technical',
                        'probability', 'potential', 'final_rank'):
                self.assertIn(key, candidate['scores'])

    def test_parity_report_is_explicit_about_non_parity(self):
        self.assertTrue(PARITY_1102.is_file())
        text = PARITY_1102.read_text(encoding='utf-8')
        self.assertIn('仍未 parity', text)
        self.assertIn('SH:688766', text)
        self.assertIn('liquidity_hard_gate', text)


@unittest.skipUnless(EVIDENCE_MONGO.is_file(), 'saved MongoDB snapshot evidence not present')
class MongoSnapshotEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mongo = json.loads(EVIDENCE_MONGO.read_text(encoding='utf-8'))
        cls.source = json.loads(EVIDENCE_1102.read_text(encoding='utf-8'))

    def test_mongo_snapshot_quality_and_identity(self):
        self.assertEqual(QUALITY.validate_scan_payload(self.mongo), [])
        self.assertEqual(self.mongo['snapshot_id'], 'funnel-input-2026-11-02-parity-v1')
        self.assertEqual(self.mongo['status'], 'partial')
        self.assertEqual(len(self.mongo['result']['candidates']), 493)
        self.assertEqual(self.mongo['parameter_hash'], self.source['parameter_hash'])

    def test_mongo_scan_matches_source_pg_snapshot_scan(self):
        left = {c['security_id']: c for c in self.mongo['result']['candidates']}
        right = {c['security_id']: c for c in self.source['result']['candidates']}
        self.assertEqual(set(left), set(right))
        for security_id in left:
            self.assertEqual(left[security_id]['signal'], right[security_id]['signal'])
            self.assertEqual(left[security_id]['scores'], right[security_id]['scores'])
            self.assertEqual(left[security_id]['reasons'], right[security_id]['reasons'])


@unittest.skipUnless(EVIDENCE_FULL.is_file(), 'saved full-universe scan evidence not present')
class FullUniverseEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(EVIDENCE_FULL.read_text(encoding='utf-8'))

    def test_full_universe_counts_and_quality(self):
        self.assertEqual(QUALITY.validate_scan_payload(self.payload), [])
        self.assertEqual(self.payload['status'], 'partial')
        self.assertEqual(len(self.payload['result']['candidates']), 4807)
        signals = {}
        for candidate in self.payload['result']['candidates']:
            signals[candidate['signal']] = signals.get(candidate['signal'], 0) + 1
        self.assertEqual(signals, {'skip': 4803, 'watch': 4})
        current = json.loads(PARAMS_561.read_text(encoding='utf-8'))
        self.assertEqual(self.payload['parameter_hash'], current['effective_parameter_hash'])

    def test_source_watches_have_exact_technical_or_reasoned_rejection(self):
        by_id = {c['security_id']: c for c in self.payload['result']['candidates']}
        for security_id, technical in (
                ('SZ:002961', 73.1), ('SZ:300400', 64.1), ('SZ:301571', 58.4)):
            candidate = by_id[security_id]
            self.assertEqual(candidate['signal'], 'skip')
            self.assertAlmostEqual(candidate['scores']['technical'], technical, places=1)
            self.assertEqual(candidate['scores']['fundamental'], 55.0)
            self.assertTrue(any('capacity:profile_limit' in reason
                                for reason in candidate['reasons']))
        self.assertEqual(by_id['SH:688766']['signal'], 'skip')
        self.assertTrue(any('qfq' in reason.lower()
                            for reason in by_id['SH:688766']['reasons']))

    def test_full_parity_report_is_explicit(self):
        text = PARITY_FULL.read_text(encoding='utf-8')
        self.assertIn('watch 数量与源同为 4', text)
        self.assertIn('sector 57', text)


@unittest.skipUnless(EVIDENCE_V4.is_file(), 'saved v4 evidence not present')
class FundamentalParityV4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(EVIDENCE_V4.read_text(encoding='utf-8'))

    def test_fundamental_missing_mode_and_counts(self):
        self.assertEqual(QUALITY.validate_scan_payload(self.payload), [])
        self.assertEqual(len(self.payload['result']['candidates']), 493)
        signals = {}
        for candidate in self.payload['result']['candidates']:
            signals[candidate['signal']] = signals.get(candidate['signal'], 0) + 1
        self.assertEqual(signals, {'skip': 489, 'watch': 4})

    def test_source_watches_technical_and_fundamental(self):
        by_id = {c['security_id']: c for c in self.payload['result']['candidates']}
        self.assertEqual(by_id['SZ:002961']['signal'], 'watch')
        self.assertAlmostEqual(by_id['SZ:002961']['scores']['technical'], 73.1, places=1)
        for security_id, technical in (('SZ:300400', 64.1), ('SZ:301571', 58.4)):
            candidate = by_id[security_id]
            self.assertEqual(candidate['signal'], 'skip')
            self.assertAlmostEqual(candidate['scores']['technical'], technical, places=1)
            self.assertEqual(candidate['scores']['fundamental'], 55.0)
            self.assertTrue(any('capacity:profile_limit' in reason
                                for reason in candidate['reasons']))
        self.assertEqual(by_id['SH:688766']['signal'], 'skip')
