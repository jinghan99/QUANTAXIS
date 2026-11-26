"""Sina board definition/membership adapter tests; no network access."""
import unittest

from run._funnel_packages import component, load_funnel_packages

BOARD = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'board_data')


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        page = kwargs['params']['page']
        node = kwargs['params']['node']
        return FakeResponse(self.pages.get((node, page), []))


def definition(board_id='sina:hangye_ZG87', name='计算机应用服务业',
               board_type='industry', code='hangye_ZG87'):
    return BOARD.BoardDefinitionRow(
        board_id=board_id, board_name=name, board_type=board_type,
        board_code=code, source='sina', source_quality='ok',
        observed_at='2026-11-03T08:00:00+00:00')


class BoardDataSourceTests(unittest.TestCase):
    def test_exchange_identity(self):
        self.assertEqual(BOARD.exchange_for_symbol('sh600000'), ('SH', '600000'))
        self.assertEqual(BOARD.exchange_for_symbol('sz300400'), ('SZ', '300400'))
        self.assertEqual(BOARD.exchange_for_symbol('bj920000'), ('BJ', '920000'))
        self.assertIsNone(BOARD.exchange_for_symbol('hk00700'))
        self.assertIsNone(BOARD.exchange_for_symbol('sh60000'))

    def test_membership_pagination_and_identity(self):
        page1 = [{'symbol': f'sh{600000 + i:06d}', 'code': f'{600000 + i:06d}'}
                 for i in range(100)]
        page2 = [{'symbol': 'sz000001', 'code': '000001'},
                 {'symbol': 'bj920000', 'code': '920000'},
                 {'symbol': 'hk00700', 'code': '00700'}]
        session = FakeSession({('hangye_ZG87', 1): page1,
                               ('hangye_ZG87', 2): page2})
        rows = BOARD.SinaBoardDataSource(session=session).fetch_members(
            [definition()], limit_per_board=102)
        self.assertEqual(len(rows), 102)
        self.assertEqual(rows[0].security_id, 'SH:600000')
        self.assertEqual(rows[-2].security_id, 'SZ:000001')
        self.assertEqual(rows[-1].security_id, 'BJ:920000')
        self.assertEqual({row.as_of_date for row in rows}, {'2026-11-03'})
        self.assertEqual(session.calls[1][1]['params']['page'], 2)

    def test_empty_members_are_rejected(self):
        session = FakeSession({})
        with self.assertRaises(BOARD.BoardDataSourceError):
            BOARD.SinaBoardDataSource(session=session).fetch_members([definition()])

    def test_definitions_are_derived_from_flow_rows(self):
        flow = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'board_flow')
        rows = [
            flow.BoardFlowRow(
                board_name='半导体', board_code='hangye_1', board_type='industry',
                pct_change=1.0, main_net_inflow=1.0, main_net_inflow_ratio_pct=1.0,
                amount=1.0, rank=1, provider='sina.MoneyFlow.ssl_bkzj_bk',
                source='sina', observed_at='2026-11-03T08:00:00+00:00'),
            flow.BoardFlowRow(
                board_name='融资融券', board_code='gn_rzrq', board_type='concept',
                pct_change=1.0, main_net_inflow=1.0, main_net_inflow_ratio_pct=1.0,
                amount=1.0, rank=1, provider='sina.MoneyFlow.ssl_bkzj_bk',
                source='sina', observed_at='2026-11-03T08:00:00+00:00'),
        ]
        definitions = BOARD.SinaBoardDataSource().definitions(rows)
        self.assertEqual([item.board_id for item in definitions],
                         ['sina:hangye_1', 'sina:gn_rzrq'])
        self.assertEqual({item.board_type for item in definitions},
                         {'industry', 'concept'})


if __name__ == '__main__':
    unittest.main()
