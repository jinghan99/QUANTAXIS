"""Board fund-flow source adapter tests; no network access."""
import unittest

from run._funnel_packages import component, load_funnel_packages

BOARD = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'board_flow')


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


SINA_ROWS = [
    {'cate_type': '2', 'category': 'hangye_1', 'name': '半导体',
     'avg_changeratio': '0.0125', 'inamount': '1000000000', 'outamount': '800000000',
     'netamount': '200000000', 'ratioamount': '0.1111'},
    {'cate_type': '2', 'category': 'hangye_2', 'name': '银行',
     'avg_changeratio': '-0.005', 'inamount': '500000000', 'outamount': '600000000',
     'netamount': '-100000000', 'ratioamount': '-0.0833'},
]


class BoardFlowSourceTests(unittest.TestCase):
    def test_sina_normalizes_real_flow(self):
        session = FakeSession(SINA_ROWS)
        source = BOARD.SinaBoardFlowSource(session=session)
        rows = source.fetch(('industry',), limit=10)
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(first.board_name, '半导体')
        self.assertEqual(first.board_type, 'industry')
        self.assertAlmostEqual(first.pct_change, 1.25)
        self.assertAlmostEqual(first.main_net_inflow, 200_000_000.0)
        self.assertAlmostEqual(first.main_net_inflow_ratio_pct, 11.11)
        self.assertEqual(first.trade_date, None)
        self.assertEqual(first.trade_date_source, 'not_reported')
        self.assertEqual(first.provider, 'sina.MoneyFlow.ssl_bkzj_bk')
        self.assertEqual(session.calls[0][1]['params']['fenlei'], '2')

    def test_empty_response_is_rejected(self):
        with self.assertRaises(BOARD.BoardFlowSourceError):
            BOARD.SinaBoardFlowSource(session=FakeSession([])).fetch(('industry',))

    def test_source_selection_is_explicit(self):
        # Any provider that is not implemented must fail loudly instead of
        # silently falling back to another source. Do not assume akshare is
        # absent: it is installed in the project environment, so calling the
        # eastmoney branch would hit the network.
        for name in ('unknown', 'eastmoney-legacy'):
            with self.assertRaises(BOARD.BoardFlowSourceError):
                BOARD.collect_board_flow(name)

    def test_limit_is_bounded(self):
        session = FakeSession(SINA_ROWS)
        rows = BOARD.SinaBoardFlowSource(session=session).fetch(('industry',), limit=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].rank, 1)

    def test_rank_is_global_across_pages(self):
        payload = [dict(SINA_ROWS[0], name=f'板块{i}', category=f'c{i}')
                   for i in range(100)]
        session = FakeSession(payload)
        rows = BOARD.SinaBoardFlowSource(session=session).fetch(('industry',), limit=150)
        self.assertEqual(len(rows), 150)
        self.assertEqual([row.rank for row in rows], list(range(1, 151)))
        self.assertEqual(session.calls[1][1]['params']['page'], 2)


if __name__ == '__main__':
    unittest.main()
