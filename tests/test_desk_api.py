"""Desk API contract tests.

The repository is a fake: these tests verify routing, status mapping and payload
shape only. They never read or write real market data.
"""
import json
import unittest

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAWebServer.desk.handlers import desk_routes  # noqa: E402
from QUANTAXIS.QASU.desk.market_repository import (  # noqa: E402
    NotFound, QueryError, Unavailable, distribution_key, limit_ratio,
    parse_identity, parse_window, rating_score)
from QUANTAXIS.QAStrategy.trend.contracts import (  # noqa: E402
    TrendQueryError, TrendUnavailable)
from tornado.testing import AsyncHTTPTestCase  # noqa: E402
from tornado.web import Application  # noqa: E402


class FakeRepository:
    def __init__(self):
        self.calls = []

    def overview(self):
        return {'counts': {'stock_list': 3, 'stock_day': 10, 'stock_day_qfq': 10,
                           'market_data_tasks': 1}, 'counts_estimated': []}

    def market_overview(self, board='all', sort='change_pct', order='desc', limit='50', offset='0'):
        self.calls.append(('market_overview', board, sort, order, limit, offset))
        if board == 'bad':
            raise QueryError('board must be all, sh, sz, bj, cyb or kcb.')
        return {'as_of': '2026-11-04', 'universe': {'up': 10}, 'stocks': {'items': []}}

    def securities(self, query='', limit='50'):
        self.calls.append(('securities', query, limit))
        if limit == 'bad':
            raise QueryError('limit must be an integer.')
        return {'securities': [], 'count': 0, 'query': query, 'limit': 50}

    def security_profile(self, security):
        self.calls.append(('security_profile', security))
        market, code = parse_identity(security)
        if security == 'SZ:999999':
            raise NotFound('security is not in the collected stock list.')
        return {'security_id': security, 'market': market, 'code': code,
                'name': '测试证券', 'industry': None, 'quote': None, 'qfq': None,
                'notes': ['日线行情未采集']}

    def kline(self, security, start, end, adjust):
        self.calls.append(('kline', security, start, end, adjust))
        parse_identity(security)
        if security == 'SZ:000004':
            raise Unavailable('No QFQ snapshot')
        if security == 'SZ:999999':
            raise NotFound('unknown security')
        return {'security': security, 'adjustment': adjust, 'rows': 0, 'bars': []}


class FakeTrendService:
    def __init__(self):
        self.calls = []

    def ranking(self, board_kind='long_60', board='all', limit='50', offset='0',
                min_score='0', strong_only=False):
        self.calls.append((board_kind, board, limit, offset, min_score, strong_only))
        if board_kind == 'bad':
            raise TrendQueryError('board_kind must be long_60 or launch_20')
        if board_kind == 'launch_20':
            raise TrendUnavailable('趋势启动榜尚未计算')
        return {'as_of': '2026-11-25', 'board_kind': board_kind,
                'ranking': {'items': [], 'total': 0}}


class DeskApiTests(AsyncHTTPTestCase):
    def get_app(self):
        self.repository = FakeRepository()
        self.trend = FakeTrendService()
        return Application(desk_routes(self.repository, object(),
                                       trend_service=self.trend))

    def fetch_json(self, path):
        response = self.fetch(path)
        return response.code, json.loads(response.body.decode('utf-8'))

    def test_overview(self):
        code, payload = self.fetch_json('/desk/overview')
        self.assertEqual(code, 200)
        self.assertEqual(payload['counts']['stock_list'], 3)

    def test_securities_passes_query_and_limit(self):
        code, payload = self.fetch_json('/desk/securities?query=000001&limit=5')
        self.assertEqual(code, 200)
        self.assertEqual(payload['count'], 0)
        self.assertEqual(self.repository.calls[-1], ('securities', '000001', '5'))

    def test_invalid_limit_is_a_client_error(self):
        code, payload = self.fetch_json('/desk/securities?limit=bad')
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')
        self.assertIn('integer', payload['error'])

    def test_security_profile_uses_collected_identity(self):
        code, payload = self.fetch_json('/desk/security-profile?security=SH:600000')
        self.assertEqual(code, 200)
        self.assertEqual(payload['name'], '测试证券')
        self.assertEqual(self.repository.calls[-1], ('security_profile', 'SH:600000'))

    def test_security_profile_bad_identity_is_a_client_error(self):
        code, payload = self.fetch_json('/desk/security-profile?security=600000')
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')

    def test_security_profile_unknown_security_is_404(self):
        code, payload = self.fetch_json('/desk/security-profile?security=SZ:999999')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_kline_defaults_to_qfq(self):
        code, payload = self.fetch_json('/desk/kline?security=SZ:000001')
        self.assertEqual(code, 200)
        self.assertEqual(payload['adjustment'], 'qfq')
        self.assertEqual(self.repository.calls[-1][1], 'SZ:000001')

    def test_missing_snapshot_is_503_not_raw_substitution(self):
        code, payload = self.fetch_json('/desk/kline?security=SZ:000004')
        self.assertEqual(code, 503)
        self.assertEqual(payload['status'], 'unavailable')
        self.assertIn('No QFQ snapshot', payload['error'])

    def test_unknown_security_is_404(self):
        code, payload = self.fetch_json('/desk/kline?security=SZ:999999')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_bad_identity_is_400(self):
        code, payload = self.fetch_json('/desk/kline?security=000001')
        self.assertEqual(code, 400)

    def test_market_overview_passes_filters(self):
        code, payload = self.fetch_json(
            '/desk/market-overview?board=cyb&sort=amount&order=asc&limit=20&offset=40')
        self.assertEqual(code, 200)
        self.assertEqual(payload['as_of'], '2026-11-04')
        self.assertEqual(self.repository.calls[-1],
                         ('market_overview', 'cyb', 'amount', 'asc', '20', '40'))

    def test_market_overview_rejects_unknown_board(self):
        code, payload = self.fetch_json('/desk/market-overview?board=bad')
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')
        self.assertIn('board', payload['error'])

    def test_trend_ranking_defaults_to_long_60(self):
        code, payload = self.fetch_json('/desk/trend-ranking')
        self.assertEqual(code, 200)
        self.assertEqual(payload['board_kind'], 'long_60')
        self.assertEqual(self.trend.calls[-1],
                         ('long_60', 'all', '50', '0', '0', False))

    def test_trend_ranking_passes_filters(self):
        code, payload = self.fetch_json(
            '/desk/trend-ranking?board_kind=long_60&board=cyb&limit=20&offset=40'
            '&min_score=70&strong_only=1')
        self.assertEqual(code, 200)
        self.assertEqual(self.trend.calls[-1],
                         ('long_60', 'cyb', '20', '40', '70', True))

    def test_trend_ranking_missing_scores_is_503(self):
        code, payload = self.fetch_json('/desk/trend-ranking?board_kind=launch_20')
        self.assertEqual(code, 503)
        self.assertEqual(payload['status'], 'unavailable')

    def test_trend_ranking_rejects_unknown_profile(self):
        code, payload = self.fetch_json('/desk/trend-ranking?board_kind=bad')
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')
        self.assertIn('board_kind', payload['error'])


class DeskValidationTests(unittest.TestCase):
    def test_identity_requires_market_prefix(self):
        self.assertEqual(parse_identity('SH:600000'), ('SH', '600000'))
        self.assertEqual(parse_identity('BJ:920002'), ('BJ', '920002'))
        for value in ('600000', 'SH600000', 'HK:00700', 'SH:60000', ''):
            with self.assertRaises(QueryError):
                parse_identity(value)

    def test_window_defaults_and_limits(self):
        start, end = parse_window(None, '2026-11-04')
        self.assertEqual(end, '2026-11-04')
        self.assertEqual(start, '2026-05-08')
        with self.assertRaises(QueryError):
            parse_window('2026-11-05', '2026-11-04')
        with self.assertRaises(QueryError):
            parse_window('2010-01-01', '2026-11-04')
        with self.assertRaises(QueryError):
            parse_window('2026-1-1', '2026-11-04')

    def test_board_limit_ratios(self):
        self.assertEqual(limit_ratio('SH', '600000', '浦发银行'), 0.10)
        self.assertEqual(limit_ratio('SZ', '000001', '平安银行'), 0.10)
        self.assertEqual(limit_ratio('SH', '600000', '*ST 浦发'), 0.05)
        self.assertEqual(limit_ratio('SZ', '300001', '特锐德'), 0.20)
        self.assertEqual(limit_ratio('SH', '688001', '华兴源创'), 0.20)
        self.assertEqual(limit_ratio('BJ', '920001', '纬达光电'), 0.30)

    def test_distribution_buckets_put_limits_first(self):
        self.assertEqual(distribution_key(-10.02, limit_down=True), 'limit_down')
        self.assertEqual(distribution_key(10.02, limit_up=True), 'limit_up')
        self.assertEqual(distribution_key(-8), 'm8')
        self.assertEqual(distribution_key(-7), 'm6')
        self.assertEqual(distribution_key(-3), 'm2')
        self.assertEqual(distribution_key(-1), 'zero')
        self.assertEqual(distribution_key(0), 'zero')
        self.assertEqual(distribution_key(1.2), 'p2')
        self.assertEqual(distribution_key(9.9), 'limit_up')

    def test_rating_is_bounded_and_directional(self):
        weak = rating_score(10, 90, 0, 0, 20, -2.5)
        strong = rating_score(90, 10, 0, 20, 0, 2.5)
        self.assertLess(weak, strong)
        self.assertGreaterEqual(weak, 1)
        self.assertLessEqual(strong, 10)


if __name__ == '__main__':
    unittest.main()
