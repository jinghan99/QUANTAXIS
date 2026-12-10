"""Security profile aggregation must only use already-collected data."""
import unittest
from datetime import date

import mongomock

mongomock.SERVER_VERSION = '5.0.5'

from run._bootstrap import configure_backend

# Core QA imports may inspect existing indexes; this test batch is authorized.
configure_backend('dev')
from QUANTAXIS.QASU.desk.market_repository import (  # noqa: E402
    MarketRepository, NotFound, QueryError)

SENTINEL = 5.877471754111438e-39


def bar(code, day, close, vol=1000.0, amount=123000000.0):
    return {'market': 'SH', 'code': code, 'security_id': f'SH:{code}',
            'date': day, 'open': close, 'high': close, 'low': close,
            'close': close, 'vol': vol, 'amount': amount,
            'source': 'TDX', 'adjustment': 'raw'}


class SecurityProfileTests(unittest.TestCase):
    def setUp(self):
        database = mongomock.MongoClient().quantaxis
        database.stock_list.insert_many([
            {'market': 'SH', 'code': '600001', 'security_id': 'SH:600001',
             'name': '样本证券', 'name_decode_status': 'decoded',
             'source': 'TDX', 'fetched_at': '2026-11-12T03:30:00+00:00'},
            {'market': 'SH', 'code': '600002', 'security_id': 'SH:600002',
             'name_decode_status': 'unavailable_gbk',
             'source': 'TDX', 'fetched_at': '2026-11-12T03:30:00+00:00'},
        ])
        database.stock_day.insert_many([
            bar('600001', '2026-11-10', 10.0),
            bar('600001', '2026-11-11', 11.0),
            bar('600002', '2026-11-11', 10.0, vol=SENTINEL, amount=SENTINEL),
        ])
        database.stock_day_qfq_canonical.insert_one({
            'environment': 'dev', 'security_id': 'SH:600001', 'status': 'completed',
            'first_date': '2020-01-02', 'last_date': '2026-11-11',
            'anchor_date': '2026-11-06'})
        database.funnel_board_memberships.insert_one({
            'security_id': 'SH:600001', 'active': True, 'board_type': 'industry',
            'board_name': '货币金融服务', 'as_of_date': date.today().isoformat(),
            'source': 'sina'})
        self.repository = MarketRepository(database, environment='dev')

    def test_profile_composes_collected_fields(self):
        payload = self.repository.security_profile('SH:600001')
        self.assertEqual(payload['security_id'], 'SH:600001')
        self.assertEqual(payload['name'], '样本证券')
        self.assertEqual(payload['listing'], {
            'source': 'TDX', 'fetched_at': '2026-11-12T03:30:00+00:00'})
        self.assertEqual(payload['industry']['board_name'], '货币金融服务')
        self.assertEqual(payload['quote']['date'], '2026-11-11')
        self.assertEqual(payload['quote']['close'], 11.0)
        self.assertEqual(payload['quote']['change_pct'], 10.0)
        self.assertFalse(payload['quote']['suspended'])
        self.assertEqual(payload['qfq']['anchor_date'], '2026-11-06')
        self.assertEqual(payload['notes'], [])

    def test_suspended_bar_is_marked_without_change(self):
        payload = self.repository.security_profile('SH:600002')
        self.assertTrue(payload['quote']['suspended'])
        self.assertIsNone(payload['quote']['change_pct'])
        self.assertIsNone(payload['name'])
        self.assertIn('名称不可用（unavailable_gbk）', payload['notes'])

    def test_missing_industry_and_snapshot_are_explicit(self):
        payload = self.repository.security_profile('SH:600002')
        self.assertIsNone(payload['industry'])
        self.assertIsNone(payload['qfq'])
        self.assertIn('行业未采集', payload['notes'])
        self.assertIn('前复权快照未采集', payload['notes'])

    def test_unlisted_security_is_not_found(self):
        with self.assertRaises(NotFound):
            self.repository.security_profile('SH:600099')

    def test_bad_identity_is_rejected(self):
        with self.assertRaises(QueryError):
            self.repository.security_profile('600001')


if __name__ == '__main__':
    unittest.main()
