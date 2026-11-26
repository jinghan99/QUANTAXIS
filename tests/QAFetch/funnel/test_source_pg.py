"""Pure source-PG helper tests; no database or network access."""
from datetime import date
import unittest

from run._funnel_packages import component, load_funnel_packages

SOURCE = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'source_pg')


def report(day: str, eps: float, publish: str = '2026-04-30') -> dict:
    return {'report_date': day, 'publish_date': publish, 'eps': eps,
            'bps': 10.0, 'roe': 10.0, 'revenue': 1.0, 'net_profit': 1.0,
            'fiscal_period': day, 'std': '{}'}


class SourcePgPureTests(unittest.TestCase):
    def test_limit_ratio_markets_and_st(self):
        self.assertEqual(SOURCE.limit_ratio('600000'), 0.10)
        self.assertEqual(SOURCE.limit_ratio('300001'), 0.20)
        self.assertEqual(SOURCE.limit_ratio('688001'), 0.20)
        self.assertEqual(SOURCE.limit_ratio('920001'), 0.30)
        self.assertEqual(SOURCE.limit_ratio('600000', '*ST测试'), 0.05)

    def test_ttm_eps_annual_and_cumulative(self):
        annual = report('2025-12-31', 1.00)
        q1 = report('2026-03-31', 0.30)
        q1_prev = report('2025-03-31', 0.20)
        self.assertEqual(SOURCE.ttm_eps([annual])[0], 1.00)
        self.assertEqual(SOURCE.ttm_eps([q1, annual, q1_prev])[0], 1.10)
        self.assertEqual(SOURCE.ttm_eps([q1, annual])[0], 1.00)
        self.assertAlmostEqual(SOURCE.ttm_eps([q1])[0], 1.20)

    def test_ttm_eps_empty(self):
        self.assertEqual(SOURCE.ttm_eps([]), (None, None))

    def test_as_date_normalizes(self):
        self.assertEqual(SOURCE.as_date('2026-10-30'), date(2026, 10, 30))
        self.assertIsNone(SOURCE.as_date(''))
        self.assertIsNone(SOURCE.as_date(None))


if __name__ == '__main__':
    unittest.main()
