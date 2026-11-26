"""Optional live read-only smoke test for the source-PG funnel adapter.

Run only when QA_SOURCE_PG_DSN is explicitly configured. It does not write
databases, start services or place orders.
"""
from datetime import date, datetime, time
from decimal import Decimal
import os
from zoneinfo import ZoneInfo
import unittest

from run._funnel_packages import component, load_funnel_packages

SOURCE = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'source_pg')
PACKAGES = load_funnel_packages()
ADAPTER = component(PACKAGES, 'QAStrategy', 'source_pg_adapter')
MODEL = component(PACKAGES, 'QAStrategy', 'model')
MODEL_SOURCE = component(PACKAGES, 'QAFetch', 'model').ModelArtifactSource
FEATURES = component(PACKAGES, 'QAIndicator', 'features').feature_frame
INDICATORS = component(PACKAGES, 'QAIndicator', 'indicators')
PARAMETERS = PACKAGES['QAStrategy'].FunnelParameters.load()
TZ = ZoneInfo('Asia/Shanghai')


@unittest.skipUnless(os.getenv('QA_SOURCE_PG_DSN'), 'QA_SOURCE_PG_DSN not configured')
class SourcePgLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = SOURCE.SourcePgReader(SOURCE.SourcePgConfig(dsn=os.environ['QA_SOURCE_PG_DSN']))
        cls.model = MODEL.FrozenXgbModel(MODEL_SOURCE(), FEATURES)
        cls.adapter = ADAPTER.SourcePgFunnelInputs(
            cls.reader, parameters=PARAMETERS, model=cls.model,
            feature_builder=FEATURES, as_of_date=date(2026, 10, 30),
            decision_time=datetime(2026, 10, 30, 20, 0, tzinfo=TZ),
            universe_limit=60)

    @classmethod
    def tearDownClass(cls):
        cls.reader.close()

    def test_1102_scan_uses_latest_membership_and_derived_board_scores(self):
        adapter = ADAPTER.SourcePgFunnelInputs(
            self.reader, parameters=PARAMETERS, model=self.model,
            feature_builder=FEATURES, as_of_date=date(2026, 11, 2),
            decision_time=datetime(2026, 11, 2, 20, 0, tzinfo=TZ),
            universe_limit=60)
        self.assertTrue(adapter.preflight()['ready'], adapter.preflight())
        context, market, stocks = adapter.load('live-1102', Decimal('1000000'))
        self.assertEqual(context.as_of_date, date(2026, 11, 2))
        self.assertEqual(adapter.last_report['membership_date'], '2026-10-30')
        self.assertGreaterEqual(len(stocks), 50)
        self.assertTrue(market.allowed_sectors)
        result = PACKAGES['QAStrategy'].FunnelScanner(
            PARAMETERS, indicators=INDICATORS).run(context, market, stocks)
        self.assertIn(result.status, ('completed', 'partial'))
        self.assertEqual(len(result.candidates), len(stocks))
        self.assertTrue(any(candidate.scores for candidate in result.candidates))


if __name__ == '__main__':
    unittest.main()
