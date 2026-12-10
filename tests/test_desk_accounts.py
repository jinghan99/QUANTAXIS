"""Desk account API contracts with a fake repository (no database writes)."""
import json
import unittest

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAWebServer.desk.handlers import desk_routes  # noqa: E402
from QUANTAXIS.QASU.desk.account_repository import (AccountConflict, AccountRepository,
                                                    money)  # noqa: E402
from QUANTAXIS.QASU.desk.market_repository import NotFound, QueryError  # noqa: E402
from tornado.testing import AsyncHTTPTestCase  # noqa: E402
from tornado.web import Application  # noqa: E402


class FakeAccounts:
    def __init__(self):
        self.calls = []
        self.created = False

    def list(self, model):
        self.calls.append(('list', model))
        return {'items': [], 'count': 0}

    def create(self, model, cookie, initial_cash, portfolio='QAPaperTrade'):
        self.calls.append(('create', model, cookie, initial_cash, portfolio))
        if cookie == 'exists':
            raise AccountConflict('account already exists in this model.')
        if cookie == 'bad':
            raise QueryError('cookie must be 3..40 letters, digits, "_" or "-".')
        return {'account_cookie': cookie, 'balance': float(initial_cash)}

    def detail(self, model, cookie):
        if cookie == 'missing':
            raise NotFound('account not found.')
        return {'account': {'account_cookie': cookie}, 'cash': 0, 'positions': [], 'operations': []}

    def funds(self, model, cookie, amount, note='manual adjustment'):
        self.calls.append(('funds', model, cookie, amount, note))
        if amount == '0':
            raise QueryError('amount must be nonzero and within 1000000000.')
        return {'account_cookie': cookie, 'cash': 1, 'balance': 1}

    def positions(self, model, cookie):
        return {'items': [], 'count': 0}

    def open_position(self, model, cookie, security_id, quantity, price, note='manual position'):
        self.calls.append(('open', model, cookie, security_id, quantity, price))
        if security_id == '000001':
            raise QueryError('security_id must be SH|SZ|BJ:NNNNNN.')
        return {'account_cookie': cookie, 'position': {'security_id': security_id}}

    def import_positions(self, model, cookie, cash, positions,
                         portfolio='QAPaperTrade', note='期初持仓导入'):
        self.calls.append(('import', model, cookie, cash, positions, portfolio))
        if cookie == 'exists':
            raise AccountConflict('account already exists and was not created by 期初导入.')
        if not positions:
            raise QueryError('positions must be a non-empty list.')
        return {'account_cookie': cookie, 'cash': float(cash), 'balance': float(cash),
                'market_value': 0.0, 'position_profit': 0.0, 'positions': len(positions)}

    def close_position(self, model, cookie, security_id):
        if security_id == 'SZ:000004':
            raise NotFound('position not found.')
        return {'account_cookie': cookie, 'security_id': security_id}


class AccountApiTests(AsyncHTTPTestCase):
    def get_app(self):
        self.accounts = FakeAccounts()
        return Application(desk_routes(object(), self.accounts))

    def send(self, path, method='GET', payload=None):
        body = None if payload is None else json.dumps(payload)
        response = self.fetch(path, method=method, body=body,
                              headers={'Content-Type': 'application/json'} if body else None)
        return response.code, (json.loads(response.body) if response.body else None)

    def test_list_and_create(self):
        code, payload = self.send('/desk/accounts?model=backtest')
        self.assertEqual(code, 200)
        self.assertEqual(payload['count'], 0)
        code, payload = self.send('/desk/accounts', 'POST',
                                  {'model': 'backtest', 'cookie': 'qa_test', 'initial_cash': '100000'})
        self.assertEqual(code, 200)
        self.assertEqual(payload['account_cookie'], 'qa_test')
        self.assertIn(('create', 'backtest', 'qa_test', '100000', 'QAPaperTrade'), self.accounts.calls)

    def test_conflict_and_validation_are_explicit(self):
        code, payload = self.send('/desk/accounts', 'POST',
                                  {'model': 'backtest', 'cookie': 'exists', 'initial_cash': '1'})
        self.assertEqual(code, 409)
        self.assertEqual(payload['status'], 'conflict')
        code, payload = self.send('/desk/accounts', 'POST',
                                  {'model': 'backtest', 'cookie': 'bad', 'initial_cash': '1'})
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')

    def test_invalid_json_is_rejected(self):
        response = self.fetch('/desk/accounts', method='POST', body='{')
        self.assertEqual(response.code, 400)

    def test_funds_and_positions(self):
        code, _ = self.send('/desk/accounts/qa_test/funds', 'POST',
                            {'model': 'backtest', 'amount': '1000', 'note': 'test'})
        self.assertEqual(code, 200)
        code, payload = self.send('/desk/accounts/qa_test/positions', 'POST',
                                  {'model': 'backtest', 'security_id': 'SH:600000',
                                   'quantity': 100, 'price': '10.00'})
        self.assertEqual(code, 200)
        self.assertEqual(payload['position']['security_id'], 'SH:600000')
        code, _ = self.send('/desk/accounts/qa_test/positions/SH:600000?model=backtest', 'DELETE')
        self.assertEqual(code, 200)
        code, payload = self.send('/desk/accounts/qa_test/positions/SZ:000004?model=backtest', 'DELETE')
        self.assertEqual(code, 404)

    def test_position_delete_accepts_percent_encoded_identity(self):
        # Browsers encode the ':' separator, so the route must match SH%3A600000 and
        # hand the unquoted SH:600000 to the repository.
        code, payload = self.send(
            '/desk/accounts/qa_test/positions/SH%3A600000?model=backtest', 'DELETE')
        self.assertEqual(code, 200)
        self.assertEqual(payload['security_id'], 'SH:600000')
        code, payload = self.send(
            '/desk/accounts/qa_test/positions/SZ%3a000004?model=backtest', 'DELETE')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_bad_identity_is_400(self):
        code, _ = self.send('/desk/accounts/qa_test/positions', 'POST',
                            {'model': 'backtest', 'security_id': '000001', 'quantity': 1, 'price': '1'})
        self.assertEqual(code, 400)

    def test_missing_detail_is_404(self):
        code, payload = self.send('/desk/accounts/missing')
        self.assertEqual(code, 404)
        self.assertEqual(payload['status'], 'unavailable')

    def test_opening_import_route(self):
        positions = [{'security_id': 'SH:601899', 'quantity': 200,
                      'average_price': '27.290', 'last_price': '26.380'}]
        code, payload = self.send('/desk/accounts/qa_real/imports', 'POST',
                                  {'model': 'realtime', 'cash': '1557.98',
                                   'positions': positions})
        self.assertEqual(code, 200)
        self.assertEqual(payload['positions'], 1)
        self.assertIn(('import', 'realtime', 'qa_real', '1557.98', positions, 'QAPaperTrade'),
                      self.accounts.calls)
        code, payload = self.send('/desk/accounts/exists/imports', 'POST',
                                  {'model': 'realtime', 'cash': '0', 'positions': positions})
        self.assertEqual(code, 409)
        self.assertEqual(payload['status'], 'conflict')
        code, payload = self.send('/desk/accounts/qa_real/imports', 'POST',
                                  {'model': 'realtime', 'cash': '0', 'positions': []})
        self.assertEqual(code, 400)
        self.assertEqual(payload['status'], 'failed')


class AccountImportRepositoryTests(unittest.TestCase):
    """Opening-import bookkeeping math against an in-memory MongoDB fake."""

    def setUp(self):
        import mongomock

        # The project bootstrap points MONGODB at a real URI; mongomock reads
        # that env var as its server version, so pin it before creating clients.
        mongomock.SERVER_VERSION = '5.0.5'
        self.database = mongomock.MongoClient().quantaxis
        self.realtime = mongomock.MongoClient().QAREALTIME
        self.database.stock_list.insert_one(
            {'market': 'SH', 'code': '601899', 'name': '紫金矿业'})
        self.repository = AccountRepository(self.database, self.realtime, environment='dev')

    def seed(self):
        return self.repository.import_positions('realtime', 'qa_real_import', '1557.98', [
            {'security_id': 'SH:513100', 'quantity': 300,
             'average_price': '2.349', 'last_price': '2.230'},
            {'security_id': 'SH:601899', 'quantity': 200,
             'average_price': '27.290', 'last_price': '26.380'},
        ])

    def test_keeps_cash_cost_and_mark_independent(self):
        result = self.seed()
        self.assertAlmostEqual(result['cash'], 1557.98)
        self.assertAlmostEqual(result['balance'], 7502.98)
        self.assertAlmostEqual(result['market_value'], 5945.0)
        self.assertAlmostEqual(result['position_profit'], -217.70)
        self.assertEqual(result['positions'], 2)

        detail = self.repository.detail('realtime', 'qa_real_import')
        rows = {row['security_id']: row for row in detail['positions']}
        self.assertEqual(rows['SH:513100']['name'], 'SH:513100')
        self.assertAlmostEqual(rows['SH:513100']['average_price'], 2.349)
        self.assertAlmostEqual(rows['SH:513100']['last_price'], 2.230)
        self.assertAlmostEqual(rows['SH:513100']['float_profit'], -35.70)
        self.assertEqual(rows['SH:601899']['name'], '紫金矿业')
        self.assertAlmostEqual(rows['SH:601899']['average_price'], 27.290)
        self.assertAlmostEqual(rows['SH:601899']['float_profit'], -182.00)

        account = detail['account']
        self.assertEqual(account['source'], 'desk_import')
        self.assertAlmostEqual(account['balance'], 7502.98)
        self.assertAlmostEqual(account['available'], 1557.98)
        self.assertEqual(detail['operations'][0]['kind'], 'position_import')
        self.assertEqual(detail['operations'][0]['positions'][0]['average_price'], 2.349)

        summary = self.repository.list('realtime')['items'][0]
        self.assertEqual(summary['account_cookie'], 'qa_real_import')
        self.assertEqual(summary['positions'], 2)
        self.assertEqual(summary['source'], 'desk_import')
        self.assertTrue(summary['trading_day'])
        self.assertAlmostEqual(summary['market_value'], 5945.0)

    def test_reimport_replaces_and_foreign_account_is_rejected(self):
        self.seed()
        again = self.repository.import_positions('realtime', 'qa_real_import', '0', [
            {'security_id': 'SH:601899', 'quantity': 100, 'average_price': '27.29'},
        ])
        self.assertEqual(again['positions'], 1)
        self.assertAlmostEqual(again['balance'], 2729.0)

        self.repository.create('realtime', 'qa_manual', '1000')
        with self.assertRaises(AccountConflict):
            self.repository.import_positions('realtime', 'qa_manual', '0', [
                {'security_id': 'SH:601899', 'quantity': 100, 'average_price': '27.29'},
            ])

    def test_invalid_import_inputs_are_rejected(self):
        cases = [
            ('-1', [{'security_id': 'SH:601899', 'quantity': 1, 'average_price': '1'}]),
            ('0', []),
            ('0', [{'security_id': '601899', 'quantity': 1, 'average_price': '1'}]),
            ('0', [{'security_id': 'SH:601899', 'quantity': 1.5, 'average_price': '1'}]),
            ('0', [{'security_id': 'SH:601899', 'quantity': 1, 'average_price': '0'}]),
            ('0', [{'security_id': 'SH:601899', 'quantity': 1, 'average_price': '1'},
                   {'security_id': 'SH:601899', 'quantity': 1, 'average_price': '1'}]),
            ('0', 'not-a-list'),
        ]
        for cash, positions in cases:
            with self.assertRaises(QueryError):
                self.repository.import_positions('realtime', 'qa_bad', cash, positions)


class MoneyTests(unittest.TestCase):
    def test_money_rounding_and_rejection(self):
        self.assertEqual(str(money('10.005')), '10.01')
        self.assertEqual(str(money('-2')), '-2.00')
        for value in ('abc', None, 'NaN'):
            with self.assertRaises(QueryError):
                money(value)


if __name__ == '__main__':
    unittest.main()
