"""Market breadth must exclude zero-volume suspension placeholders."""
import unittest

import mongomock

mongomock.SERVER_VERSION = '5.0.5'

from run._bootstrap import configure_backend

# Core QA imports may inspect existing indexes; this test batch is authorized.
configure_backend('dev')
from QUANTAXIS.QASU.desk.market_repository import MarketRepository  # noqa: E402

SENTINEL = 5.877471754111438e-39


def bar(code, day, close, vol=1000.0, amount=100000.0):
    return {'market': 'SH', 'code': code, 'security_id': f'SH:{code}',
            'date': day, 'open': close, 'high': close, 'low': close,
            'close': close, 'vol': vol, 'amount': amount,
            'adj': None, 'anchor': None}


class SuspendedBreadthTests(unittest.TestCase):
    def setUp(self):
        database = mongomock.MongoClient().quantaxis
        for code, name in (('600001', '正常一'), ('600002', '正常二'), ('600003', '停牌股')):
            database.stock_list.insert_one(
                {'market': 'SH', 'code': code, 'security_id': f'SH:{code}', 'name': name})
        for day, closes in (('2026-11-04', (10, 10, 10)),
                            ('2026-11-05', (10, 10, 10))):
            for code, close in zip(('600001', '600002', '600003'), closes):
                database.stock_day.insert_one(bar(code, day, close))
        database.stock_day.insert_one(bar('600001', '2026-11-06', 11.0))
        database.stock_day.insert_one(bar('600002', '2026-11-06', 9.0))
        database.stock_day.insert_one(
            bar('600003', '2026-11-06', 10.0, vol=SENTINEL, amount=SENTINEL))
        self.repository = MarketRepository(database, environment='dev')

    def test_suspended_row_is_excluded_from_breadth_and_marked(self):
        payload = self.repository.market_overview(limit=10)
        self.assertEqual(payload['as_of'], '2026-11-06')
        universe = payload['universe']
        self.assertEqual((universe['up'], universe['down'], universe['flat']), (1, 1, 0))
        self.assertEqual(universe['suspended'], 1)
        self.assertEqual(universe['traded'], 2)
        self.assertEqual(sum(item['count'] for item in payload['distribution']), 2)
        self.assertEqual(payload['rating']['inputs']['up_ratio'], 0.5)

        rows = {row['security_id']: row for row in payload['stocks']['items']}
        self.assertTrue(rows['SH:600003']['suspended'])
        self.assertIsNone(rows['SH:600003']['change_pct'])
        self.assertFalse(rows['SH:600001']['suspended'])
        self.assertEqual(rows['SH:600001']['change_pct'], 10.0)


if __name__ == '__main__':
    unittest.main()
