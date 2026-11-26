"""TDX financial source tests; no network access."""
from datetime import date
import unittest

import pandas as pd

from run._funnel_packages import component, load_funnel_packages

FIN = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'financial')


class FinancialSourceTests(unittest.TestCase):
    def test_exchange_identity(self):
        self.assertEqual(FIN.exchange_for_code('600000'), 'SH')
        self.assertEqual(FIN.exchange_for_code('688766'), 'SH')
        self.assertEqual(FIN.exchange_for_code('000001'), 'SZ')
        self.assertEqual(FIN.exchange_for_code('300400'), 'SZ')
        self.assertEqual(FIN.exchange_for_code('920000'), 'BJ')
        self.assertIsNone(FIN.exchange_for_code('430001'))
        self.assertIsNone(FIN.exchange_for_code('60000'))

    def test_quarter_end_dates_and_deadline_estimate(self):
        dates = FIN.quarter_end_dates(date(2026, 11, 3), 8)
        self.assertEqual(dates[:4], [date(2026, 9, 30), date(2026, 6, 30),
                                     date(2026, 3, 31), date(2025, 12, 31)])
        self.assertEqual(FIN.publish_date_estimate(date(2026, 9, 30)),
                         date(2026, 10, 31))
        self.assertEqual(FIN.publish_date_estimate(date(2026, 6, 30)),
                         date(2026, 8, 31))
        self.assertEqual(FIN.publish_date_estimate(date(2026, 3, 31)),
                         date(2026, 4, 30))
        self.assertEqual(FIN.publish_date_estimate(date(2025, 12, 31)),
                         date(2026, 4, 30))

    def test_rows_from_frame(self):
        frame = pd.DataFrame([
            {'001': 0.52, '004': 22.63, '006': 2.142, '074': 46_573_000_000.0,
             '096': 17_861_000_000.0, '183': 1.42, '184': 1.49, '210': 91.84},
            {'001': None, '004': None, '006': None, '074': None,
             '096': None, '183': None, '184': None, '210': None},
        ], index=['600000', '430001'])
        rows = FIN.rows_from_frame(frame, date(2026, 3, 31),
                                   observed_at='2026-11-03T08:00:00+00:00')
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.security_id, 'SH:600000')
        self.assertEqual(row.fiscal_period, '一季报')
        self.assertAlmostEqual(row.eps, 0.52)
        self.assertAlmostEqual(row.bps, 22.63)
        self.assertAlmostEqual(row.roe_pct, 2.142)
        self.assertAlmostEqual(row.revenue_growth_pct, 1.42)
        self.assertAlmostEqual(row.debt_ratio_pct, 91.84)
        self.assertEqual(row.publish_date, None)
        self.assertEqual(row.publish_date_estimate, '2026-04-30')
        self.assertEqual(row.publish_date_source, 'regulatory_deadline_estimate')
        self.assertAlmostEqual(row.std['total_operating_rev_yoy'], 1.42)

    def test_missing_columns_are_rejected(self):
        frame = pd.DataFrame([{'001': 0.1}], index=['600000'])
        with self.assertRaises(FIN.FinancialSourceError):
            FIN.rows_from_frame(frame, date(2026, 3, 31),
                                observed_at='2026-11-03T08:00:00+00:00')


if __name__ == '__main__':
    unittest.main()
