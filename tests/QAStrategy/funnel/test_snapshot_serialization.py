"""Round-trip tests for frozen funnel input contract serialization."""
from datetime import date
from decimal import Decimal
import unittest

import pandas as pd

from run._funnel_packages import component, load_funnel_packages
from tests.QAStrategy.funnel.support import context, market, stock

SNAPSHOT = component(load_funnel_packages(('QAStrategy',)), 'QAStrategy', 'snapshot')


class SnapshotSerializationTests(unittest.TestCase):
    def test_context_roundtrip(self):
        value = context()
        restored = SNAPSHOT.decode_context(SNAPSHOT.encode_context(value))
        self.assertEqual(restored.run_id, value.run_id)
        self.assertEqual(restored.as_of_date, value.as_of_date)
        self.assertEqual(restored.decision_time, value.decision_time)
        self.assertEqual(restored.trading_dates, value.trading_dates)
        self.assertEqual(restored.budget_yuan, value.budget_yuan)
        self.assertIsInstance(restored.budget_yuan, Decimal)

    def test_market_roundtrip(self):
        value = market()
        restored = SNAPSHOT.decode_market(SNAPSHOT.encode_market(value))
        self.assertEqual(restored.phase, value.phase)
        self.assertEqual(restored.allowed_sectors, value.allowed_sectors)
        self.assertEqual(restored.evidence, value.evidence)

    def test_stock_roundtrip(self):
        value = stock()
        restored = SNAPSHOT.decode_stock(SNAPSHOT.encode_stock(value))
        self.assertEqual(restored.security_id, value.security_id)
        self.assertEqual(restored.name, value.name)
        self.assertEqual(restored.sector, value.sector)
        self.assertEqual(restored.listed_date, value.listed_date)
        self.assertEqual(restored.raw_evidence, value.raw_evidence)
        self.assertEqual(restored.qfq_evidence, value.qfq_evidence)
        self.assertEqual(restored.industry, value.industry)
        self.assertEqual(restored.cycle_sector, value.cycle_sector)
        self.assertEqual(restored.adjustment_anchor, value.adjustment_anchor)
        self.assertEqual(restored.sector_input, value.sector_input)
        self.assertEqual(restored.fundamental, value.fundamental)
        self.assertEqual(restored.probability, value.probability)
        self.assertEqual(restored.overlay, value.overlay)
        self.assertEqual(restored.crowding_tags, value.crowding_tags)
        pd.testing.assert_frame_equal(restored.qfq_bars, value.qfq_bars, check_dtype=False)
        self.assertIsInstance(restored.qfq_bars.date.iloc[-1], date)

    def test_snapshot_preserves_run_scope(self):
        value = context()
        restored = SNAPSHOT.decode_context(SNAPSHOT.encode_context(value))
        self.assertEqual(restored.environment, 'dev')
        self.assertEqual(restored.strategy_id, 'funnel')


if __name__ == '__main__':
    unittest.main()
