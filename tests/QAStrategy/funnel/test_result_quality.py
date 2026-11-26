"""Quality checks for saved research scan payloads."""
from copy import deepcopy
import unittest

from run._funnel_packages import component, load_funnel_packages

QUALITY = component(load_funnel_packages(('QAStrategy',)), 'QAStrategy', 'result_quality')

BASE = {
    'as_of_date': '2026-10-30',
    'decision_time': '2026-10-30T20:00:00+08:00',
    'production_eligible': False,
    'result': {
        'status': 'partial',
        'candidates': [{
            'security_id': 'SH:600000',
            'signal': 'watch',
            'scores': {
                'total': 50.0, 'macro': 80.0, 'sector': 55.0,
                'fundamental': 60.0, 'technical': 70.0, 'probability': 60.0,
                'potential': 65.0, 'final_rank': 58.0,
            },
            'details': {'evidence': {
                'raw': {'observed_date': '2026-10-30',
                        'available_at': '2026-10-30T16:00:00+08:00'},
                'qfq': {'observed_date': '2026-10-30',
                        'available_at': '2026-10-30T16:00:00+08:00'},
            }},
        }],
    },
}


class ResultQualityTests(unittest.TestCase):
    def test_valid_payload(self):
        self.assertEqual(QUALITY.validate_scan_payload(BASE), [])

    def test_nan_duplicate_and_missing_scores(self):
        payload = deepcopy(BASE)
        payload['result']['candidates'][0]['scores']['total'] = float('nan')
        payload['result']['candidates'][0]['scores'].pop('potential')
        payload['result']['candidates'].append(deepcopy(payload['result']['candidates'][0]))
        errors = QUALITY.validate_scan_payload(payload)
        self.assertTrue(any('nonfinite' in e for e in errors))
        self.assertTrue(any('missing scores' in e for e in errors))
        self.assertTrue(any('duplicate' in e for e in errors))

    def test_future_evidence_and_production_flag(self):
        payload = deepcopy(BASE)
        payload['production_eligible'] = True
        payload['result']['candidates'][0]['details']['evidence']['raw']['available_at'] = \
            '2026-10-31T16:00:00+08:00'
        errors = QUALITY.validate_scan_payload(payload)
        self.assertTrue(any('production_eligible' in e for e in errors))
        self.assertTrue(any('available after decision' in e for e in errors))

    def test_invalid_status_and_signal(self):
        payload = deepcopy(BASE)
        payload['result']['status'] = 'success'
        payload['result']['candidates'][0]['signal'] = 'hold'
        errors = QUALITY.validate_scan_payload(payload)
        self.assertTrue(any('status invalid' in e for e in errors))
        self.assertTrue(any('signal invalid' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
