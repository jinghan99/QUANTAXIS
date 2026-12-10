"""Desk board endpoints: routing contract, merge/sort rules and snapshot age.

These tests use a fake repository for HTTP routing and pure functions for the
merge/sort/freshness rules; they never read or write real board data.
"""
import json
import types
import unittest
from datetime import time

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAWebServer.desk.handlers import desk_routes  # noqa: E402
from QUANTAXIS.QASU.desk.board_repository import (  # noqa: E402
    BoardRepository, compute_streak, expected_snapshot_date, history_status,
    merge_board_rows, sort_member_rows)
from QUANTAXIS.QASU.desk.market_repository import (  # noqa: E402
    NotFound, QueryError, Unavailable)
from tornado.testing import AsyncHTTPTestCase  # noqa: E402
from tornado.web import Application  # noqa: E402


class FakeBoardRepository:
    def __init__(self):
        self.calls = []

    def boards(self, board_type='all', as_of_date=None, query='', sort='net_inflow',
               order='desc', limit='50', offset='0', has_flow='0',
               has_members='0'):
        self.calls.append(('boards', board_type, as_of_date, query, sort, order,
                           limit, offset, has_flow, has_members))
        if board_type == 'bad':
            raise QueryError('board_type must be all, industry or concept.')
        if sort == 'bad':
            raise QueryError('sort must be net_inflow, pct_change, amount, score, '
                             'members, name.')
        if as_of_date == '2026-01-01':
            raise NotFound('no completed board snapshot for 2026-01-01.')
        if query == 'nodata':
            raise Unavailable('no completed board snapshot has been collected.')
        return {'as_of_date': '2026-12-08', 'items': [], 'total': 0,
                'snapshot': {'stats': {}}, 'notes': []}

    def members(self, board_id='', as_of_date=None, query='', limit='50',
                offset='0', board_code='', sort='code', order='asc'):
        self.calls.append(('members', board_id, as_of_date, query, limit, offset,
                           board_code, sort, order))
        if not board_id and not board_code:
            raise QueryError('board_id or board_code is required.')
        if board_id == 'bad' or board_code == 'bad code':
            raise QueryError('board identity is invalid.')
        if board_id == 'sina:missing' or board_code == 'missing':
            raise NotFound('board is not in the collected board definitions.')
        return {'board': {'board_id': board_id or f'sina:{board_code}'},
                'items': [], 'total': 0}

    def flow_history(self, board_id='', board_code='', days='30'):
        self.calls.append(('flow_history', board_id, board_code, days))
        if not board_id and not board_code:
            raise QueryError('board_id or board_code is required.')
        if board_code == 'missing':
            raise NotFound('board is not in the collected board definitions.')
        if days == 'bad':
            raise QueryError('days must be an integer.')
        return {'status': 'available', 'points': [], 'board': {'board_code': board_code}}

    def security_boards(self, security='', as_of_date=None):
        self.calls.append(('security_boards', security, as_of_date))
        if security == '600000':
            raise QueryError('security must look like SH:600000.')
        return {'security_id': security, 'industry': [], 'concept': [], 'total': 0}


class DeskBoardApiTests(AsyncHTTPTestCase):
    def get_app(self):
        self.boards = FakeBoardRepository()
        return Application(desk_routes(object(), object(),
                                       board_repository=self.boards))

    def fetch_json(self, path):
        response = self.fetch(path)
        return response.code, json.loads(response.body.decode('utf-8'))

    def test_boards_defaults(self):
        code, payload = self.fetch_json('/desk/boards')
        self.assertEqual(code, 200)
        self.assertEqual(payload['as_of_date'], '2026-12-08')
        self.assertEqual(self.boards.calls[-1],
                         ('boards', 'all', None, '', 'net_inflow', 'desc',
                          '50', '0', '0', '0'))

    def test_boards_passes_filters(self):
        code, _ = self.fetch_json(
            '/desk/boards?board_type=concept&as_of_date=2026-12-08&query=hangye'
            '&sort=net_inflow&order=asc&limit=20&offset=40&has_flow=1&has_members=1')
        self.assertEqual(code, 200)
        self.assertEqual(self.boards.calls[-1],
                         ('boards', 'concept', '2026-12-08', 'hangye', 'net_inflow',
                          'asc', '20', '40', '1', '1'))

    def test_boards_rejects_unknown_type(self):
        code, payload = self.fetch_json('/desk/boards?board_type=bad')
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')
        self.assertIn('board_type', payload['error'])

    def test_boards_rejects_unknown_sort(self):
        code, payload = self.fetch_json('/desk/boards?sort=bad')
        self.assertEqual(code, 400)
        self.assertIn('sort', payload['error'])

    def test_boards_missing_date_is_404(self):
        code, payload = self.fetch_json('/desk/boards?as_of_date=2026-01-01')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_boards_no_collection_is_503(self):
        code, payload = self.fetch_json('/desk/boards?query=nodata')
        self.assertEqual(code, 503)
        self.assertEqual(payload['status'], 'unavailable')

    def test_members_defaults(self):
        code, payload = self.fetch_json(
            '/desk/board-members?board_id=sina%3Ahangye_ZG87')
        self.assertEqual(code, 200)
        self.assertEqual(payload['board']['board_id'], 'sina:hangye_ZG87')
        self.assertEqual(self.boards.calls[-1],
                         ('members', 'sina:hangye_ZG87', None, '', '50', '0',
                          '', 'code', 'asc'))

    def test_members_passes_code_sort_and_pagination(self):
        code, _ = self.fetch_json(
            '/desk/board-members?board_code=hangye_ZG87&as_of_date=2026-12-08'
            '&query=600&limit=10&offset=20&sort=change_pct&order=desc')
        self.assertEqual(code, 200)
        self.assertEqual(self.boards.calls[-1],
                         ('members', '', '2026-12-08', '600', '10', '20',
                          'hangye_ZG87', 'change_pct', 'desc'))

    def test_members_bad_identity_is_400(self):
        code, payload = self.fetch_json('/desk/board-members?board_id=bad')
        self.assertEqual(code, 400)
        self.assertIn('board identity', payload['error'])

    def test_members_unknown_board_is_404(self):
        code, payload = self.fetch_json(
            '/desk/board-members?board_code=missing')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_flow_history_defaults_and_params(self):
        code, _ = self.fetch_json(
            '/desk/board-flow-history?board_code=hangye_ZG87')
        self.assertEqual(code, 200)
        self.assertEqual(self.boards.calls[-1],
                         ('flow_history', '', 'hangye_ZG87', '30'))
        code, _ = self.fetch_json(
            '/desk/board-flow-history?board_code=hangye_ZG87&days=60')
        self.assertEqual(code, 200)
        self.assertEqual(self.boards.calls[-1],
                         ('flow_history', '', 'hangye_ZG87', '60'))

    def test_flow_history_requires_board_identity(self):
        code, payload = self.fetch_json('/desk/board-flow-history')
        self.assertEqual(code, 400)
        self.assertIn('board_id or board_code', payload['error'])

    def test_flow_history_missing_board_is_404(self):
        code, payload = self.fetch_json(
            '/desk/board-flow-history?board_code=missing')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_security_boards_defaults(self):
        code, payload = self.fetch_json(
            '/desk/security-boards?security=SH%3A600000')
        self.assertEqual(code, 200)
        self.assertEqual(payload['security_id'], 'SH:600000')
        self.assertEqual(self.boards.calls[-1],
                         ('security_boards', 'SH:600000', None))

    def test_security_boards_bad_identity_is_400(self):
        code, payload = self.fetch_json('/desk/security-boards?security=600000')
        self.assertEqual(code, 400)
        self.assertIn('security', payload['error'])


def definition(board_id, code, name, board_type='industry'):
    return {'board_id': board_id, 'board_code': code,
            'board_name': name, 'board_type': board_type}


def flow(name, code, board_type, net, pct=None, quality='partial', provider=None):
    return {'board_id': f'sina:{code}', 'board_code': code,
            'board_name': name, 'board_type': board_type,
            'real_main_flow': net, 'pct_change': pct,
            'real_main_flow_ratio': 1.5, 'amount': 100.0,
            'board_flow_score': 75.0, 'trade_date': None,
            'trade_date_source': 'not_reported', 'coverage_ratio': 1.0,
            'provider': provider or 'sina.MoneyFlow.ssl_bkzj_bk',
            'source_quality': quality}


class HistoryStatusTests(unittest.TestCase):
    def test_status_classifies_drawable_repeated_and_insufficient(self):
        self.assertEqual(history_status([1.0, 2.0]), 'available')
        self.assertEqual(history_status([1.0, 1.0, 1.0]), 'repeated')
        self.assertEqual(history_status([1.0]), 'unavailable')
        self.assertEqual(history_status([]), 'unavailable')


class ComputeStreakTests(unittest.TestCase):
    def test_positive_streak_ends_at_latest(self):
        series = {'2026-12-04': 1.0, '2026-12-07': 2.0, '2026-12-08': 3.0}
        dates = ['2026-12-03', '2026-12-04', '2026-12-07', '2026-12-08']
        streak, status = compute_streak(series, dates)
        self.assertEqual((streak, status), (3, 'available'))

    def test_zero_or_negative_breaks_the_streak(self):
        series = {'2026-12-07': 2.0, '2026-12-08': -1.0}
        dates = ['2026-12-07', '2026-12-08']
        self.assertEqual(compute_streak(series, dates), (0, 'available'))

    def test_missing_date_breaks_the_streak(self):
        series = {'2026-12-04': 1.0, '2026-12-08': 3.0}
        dates = ['2026-12-04', '2026-12-07', '2026-12-08']
        self.assertEqual(compute_streak(series, dates), (1, 'available'))

    def test_missing_latest_date_is_unavailable(self):
        series = {'2026-12-04': 1.0, '2026-12-07': 2.0}
        dates = ['2026-12-04', '2026-12-07', '2026-12-08']
        self.assertEqual(compute_streak(series, dates), (None, 'unavailable'))

    def test_repeated_source_values_never_produce_a_streak(self):
        series = {'2026-12-07': 5.0, '2026-12-08': 5.0}
        dates = ['2026-12-07', '2026-12-08']
        self.assertEqual(compute_streak(series, dates), (None, 'repeated'))


class MergeBoardRowsTests(unittest.TestCase):
    def setUp(self):
        self.definitions = [
            definition('sina:hangye_ZG87', 'hangye_ZG87', '计算机应用服务业'),
            definition('sina:hangye_ZE48', 'hangye_ZE48', '土木工程建筑业'),
            definition('sina:hangye_ZJ68', 'hangye_ZJ68', '土木工程建筑业'),
            definition('sina:gn_1', 'gn_1', '融资融券', 'concept'),
        ]
        self.counts = {'sina:hangye_ZG87': 10, 'sina:hangye_ZE48': 2,
                       'sina:gn_1': 3}
        self.flows = {
            'hangye_ZG87': flow('计算机应用服务业', 'hangye_ZG87', 'industry', 50.0, 3.5),
            'hangye_ZJ68': flow('土木工程建筑业', 'hangye_ZJ68', 'industry', -5.0, -1.0),
            'gn_1': flow('融资融券', 'gn_1', 'concept', 8.0, 0.5),
        }

    def test_join_uses_code_not_duplicated_names(self):
        rows = merge_board_rows(self.definitions, self.counts, self.flows)
        self.assertEqual(len(rows), 4)
        by_code = {row['board_code']: row for row in rows}
        self.assertEqual(by_code['hangye_ZE48']['member_count'], 2)
        self.assertIsNone(by_code['hangye_ZE48']['net_inflow'])
        self.assertEqual(by_code['hangye_ZE48']['flow_status'], 'unavailable')
        self.assertEqual(by_code['hangye_ZJ68']['net_inflow'], -5.0)
        self.assertEqual(by_code['hangye_ZJ68']['member_count'], 0)
        self.assertEqual(by_code['hangye_ZJ68']['members_status'], 'unavailable')

    def test_type_filter_and_search_by_name_or_code(self):
        industry = merge_board_rows(self.definitions, self.counts, self.flows,
                                    board_type='industry')
        self.assertTrue(all(row['board_type'] == 'industry' for row in industry))
        concept = merge_board_rows(self.definitions, self.counts, self.flows,
                                   board_type='concept')
        self.assertEqual([row['board_code'] for row in concept], ['gn_1'])
        searched = merge_board_rows(self.definitions, self.counts, self.flows,
                                    search='土木')
        self.assertEqual({row['board_code'] for row in searched},
                         {'hangye_ZE48', 'hangye_ZJ68'})
        by_code = merge_board_rows(self.definitions, self.counts, self.flows,
                                   search='zg87')
        self.assertEqual([row['board_code'] for row in by_code], ['hangye_ZG87'])

    def test_has_flow_and_has_members_filters(self):
        with_flow = merge_board_rows(self.definitions, self.counts, self.flows,
                                     has_flow=True)
        self.assertTrue(all(row['flow_status'] == 'available' for row in with_flow))
        with_members = merge_board_rows(self.definitions, self.counts, self.flows,
                                        has_members=True)
        self.assertTrue(all(row['members_status'] == 'available'
                            for row in with_members))
        self.assertEqual({row['board_code'] for row in with_members},
                         {'hangye_ZG87', 'hangye_ZE48', 'gn_1'})

    def test_net_inflow_sort_puts_missing_last_in_both_orders(self):
        desc = merge_board_rows(self.definitions, self.counts, self.flows,
                                sort='net_inflow', order='desc')
        self.assertEqual([row['board_code'] for row in desc],
                         ['hangye_ZG87', 'gn_1', 'hangye_ZJ68',
                          'hangye_ZE48'])
        asc = merge_board_rows(self.definitions, self.counts, self.flows,
                               sort='net_inflow', order='asc')
        self.assertEqual([row['board_code'] for row in asc],
                         ['hangye_ZJ68', 'gn_1', 'hangye_ZG87',
                          'hangye_ZE48'])

    def test_flow_only_board_is_included_with_node_fields(self):
        rows = merge_board_rows(
            self.definitions, {}, {'gn_1': flow('融资融券', 'gn_1', 'concept', 8.0)})
        concept = [row for row in rows if row['board_code'] == 'gn_1'][0]
        self.assertEqual(concept['board_name'], '融资融券')
        self.assertEqual(concept['flow_status'], 'available')
        self.assertEqual(concept['provider'], 'sina.MoneyFlow.ssl_bkzj_bk')
        self.assertEqual(concept['coverage_ratio'], 1.0)

    def test_name_sort_is_deterministic(self):
        rows = merge_board_rows(self.definitions, self.counts, self.flows,
                                board_type='industry', sort='name', order='asc')
        self.assertEqual([row['board_name'] for row in rows],
                         ['土木工程建筑业', '土木工程建筑业', '计算机应用服务业'])

    def test_streaks_are_attached_and_sortable(self):
        streaks = {'hangye_ZG87': (5, 'available'), 'gn_1': (2, 'available'),
                   'hangye_ZJ68': (None, 'repeated')}
        rows = merge_board_rows(self.definitions, self.counts, self.flows,
                                streaks=streaks)
        by_code = {row['board_code']: row for row in rows}
        self.assertEqual(by_code['hangye_ZG87']['streak'], 5)
        self.assertEqual(by_code['hangye_ZJ68']['streak_status'], 'repeated')
        self.assertIsNone(by_code['hangye_ZE48']['streak'])
        ordered = merge_board_rows(self.definitions, self.counts, self.flows,
                                   sort='streak', order='desc', streaks=streaks)
        self.assertEqual([row['board_code'] for row in ordered[:2]],
                         ['hangye_ZG87', 'gn_1'])
        self.assertIn(ordered[-1]['board_code'], {'hangye_ZE48', 'hangye_ZJ68'})


class SortMemberRowsTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {'code': '600000', 'quote': {'close': 10.0, 'change_pct': 1.0,
                                         'amount': 100.0}},
            {'code': '000001', 'quote': {'close': 12.0, 'change_pct': -2.0,
                                         'amount': 200.0}},
            {'code': '300001', 'quote': None},
            {'code': '600001', 'quote': {'close': None, 'change_pct': None,
                                         'amount': None}},
        ]

    def test_code_sort_keeps_missing_last(self):
        rows = sort_member_rows(self.items, 'code', 'asc')
        self.assertEqual([row['code'] for row in rows],
                         ['000001', '300001', '600000', '600001'])

    def test_quote_sort_puts_missing_quotes_last(self):
        rows = sort_member_rows(self.items, 'change_pct', 'desc')
        self.assertEqual([row['code'] for row in rows],
                         ['600000', '000001', '300001', '600001'])
        rows = sort_member_rows(self.items, 'amount', 'asc')
        self.assertEqual([row['code'] for row in rows],
                         ['600000', '000001', '300001', '600001'])


class ExpectedSnapshotDateTests(unittest.TestCase):
    def test_trading_day_before_deadline_expects_previous_day(self):
        self.assertEqual(expected_snapshot_date(
            today='2026-12-09', now=time(9, 21), is_trading_day=True,
            previous_trading_day='2026-12-08'), '2026-12-08')

    def test_trading_day_after_deadline_expects_today(self):
        self.assertEqual(expected_snapshot_date(
            today='2026-12-09', now=time(16, 30), is_trading_day=True,
            previous_trading_day='2026-12-08'), '2026-12-09')

    def test_holiday_expects_previous_trading_day(self):
        self.assertEqual(expected_snapshot_date(
            today='2026-12-12', now=time(20, 0), is_trading_day=False,
            previous_trading_day='2026-12-11'), '2026-12-11')

    def test_missing_calendar_returns_none(self):
        self.assertIsNone(expected_snapshot_date(
            today='2026-12-09', now=time(9, 21), is_trading_day=False,
            previous_trading_day=None))


class BoardRepositoryValidationTests(unittest.TestCase):
    def setUp(self):
        self.repository = BoardRepository(types.SimpleNamespace(name='quantaxis'), environment='dev')

    def test_database_must_be_quantaxis(self):
        with self.assertRaises(ValueError):
            BoardRepository(types.SimpleNamespace(name='other'), environment='dev')

    def test_board_type_is_validated_before_any_query(self):
        with self.assertRaises(QueryError):
            self.repository.boards(board_type='bad')

    def test_sort_order_flags_and_page_bounds_are_validated(self):
        with self.assertRaises(QueryError):
            self.repository.boards(sort='bad')
        with self.assertRaises(QueryError):
            self.repository.boards(order='sideways')
        with self.assertRaises(QueryError):
            self.repository.boards(has_flow='maybe')
        with self.assertRaises(QueryError):
            self.repository.boards(limit='0')
        with self.assertRaises(QueryError):
            self.repository.boards(limit='201')
        with self.assertRaises(QueryError):
            self.repository.boards(offset='bad')
        with self.assertRaises(QueryError):
            self.repository.boards(as_of_date='2026-1-1')

    def test_members_require_identity_and_valid_sort(self):
        with self.assertRaises(QueryError):
            self.repository.members('')
        with self.assertRaises(QueryError):
            self.repository.members(board_code='bad code')
        with self.assertRaises(QueryError):
            self.repository.members(board_code='hangye_ZG87', sort='bad')
        with self.assertRaises(QueryError):
            self.repository.members(board_code='hangye_ZG87', order='sideways')

    def test_history_days_and_security_identity_are_validated(self):
        with self.assertRaises(QueryError):
            self.repository.flow_history(board_code='hangye_ZG87', days='3')
        with self.assertRaises(QueryError):
            self.repository.flow_history(board_code='hangye_ZG87', days='121')
        with self.assertRaises(QueryError):
            self.repository.flow_history()
        with self.assertRaises(QueryError):
            self.repository.security_boards('600000')


if __name__ == '__main__':
    unittest.main()
