"""Financial Mongo persistence tests using mongomock."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

FETCH = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'financial')
REPO = component(load_funnel_packages(('QASU',)), 'QASU', 'financial').FinancialRepository


def reports():
    return [
        FETCH.FinancialReport(
            record_id='rec-1', security_id='SH:600000', code='600000',
            exchange='SH', report_date='2026-09-30', publish_date=None,
            publish_date_estimate='2026-10-31',
            publish_date_source='regulatory_deadline_estimate',
            fiscal_period='三季报', eps=0.8, bps=23.0, roe_pct=3.2,
            revenue=70_000_000_000.0, net_profit=25_000_000_000.0,
            revenue_growth_pct=2.0, profit_growth_pct=3.0,
            debt_ratio_pct=91.0,
            std={'total_operating_rev_yoy': 2.0,
                 'net_profit_attr_parent_yoy': 3.0,
                 'debt_asset_ratio': 91.0},
            source='tdx', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
        FETCH.FinancialReport(
            record_id='rec-2', security_id='SH:600000', code='600000',
            exchange='SH', report_date='2026-06-30', publish_date=None,
            publish_date_estimate='2026-08-31',
            publish_date_source='regulatory_deadline_estimate',
            fiscal_period='中报', eps=0.6, bps=22.5, roe_pct=2.5,
            revenue=45_000_000_000.0, net_profit=18_000_000_000.0,
            revenue_growth_pct=1.0, profit_growth_pct=1.5,
            debt_ratio_pct=91.5,
            std={'total_operating_rev_yoy': 1.0,
                 'net_profit_attr_parent_yoy': 1.5,
                 'debt_asset_ratio': 91.5},
            source='tdx', source_quality='ok',
            observed_at='2026-11-03T08:00:00+00:00'),
    ]


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class FinancialRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = REPO(self.db)
        self.repo.initialize()

    def test_save_and_readback(self):
        receipt = self.repo.save(reports(), source='tdx',
                                 observed_at='2026-11-03T08:00:00+00:00')
        self.assertEqual(receipt['saved_count'], 2)
        self.assertEqual(receipt['report_dates'], ['2026-06-30', '2026-09-30'])
        rows = self.repo.reports('SH:600000', as_of_date='2026-11-03', limit=8)
        self.assertEqual([row['report_date'] for row in rows],
                         ['2026-09-30', '2026-06-30'])
        self.assertEqual(rows[0]['publish_date'], '2026-10-31')
        self.assertEqual(rows[0]['std']['debt_asset_ratio'], 91.0)

    def test_as_of_filter_uses_publish_estimate(self):
        self.repo.save(reports(), source='tdx',
                       observed_at='2026-11-03T08:00:00+00:00')
        rows = self.repo.reports('SH:600000', as_of_date='2026-09-15', limit=8)
        self.assertEqual([row['report_date'] for row in rows], ['2026-06-30'])

    def test_save_is_idempotent_by_security_report_source(self):
        self.repo.save(reports(), source='tdx',
                       observed_at='2026-11-03T08:00:00+00:00', run_id='fin-1')
        self.repo.save(reports(), source='tdx',
                       observed_at='2026-11-03T09:00:00+00:00', run_id='fin-2')
        self.assertEqual(self.db.funnel_financial_reports.count_documents({}), 2)
        self.assertEqual(self.db.funnel_financial_runs.count_documents({}), 2)

    def test_empty_input_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save([], source='tdx',
                           observed_at='2026-11-03T08:00:00+00:00')


if __name__ == '__main__':
    unittest.main()
