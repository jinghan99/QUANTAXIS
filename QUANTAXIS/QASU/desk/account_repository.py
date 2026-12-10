"""Manual QIFI account persistence for the desk UI.

Accounts are stored where the existing QIFI endpoints read them:
``quantaxis.history`` (backtest, one document per trading day) and
``QAREALTIME.account`` (realtime). Cash and positions are adjusted explicitly
and every mutation is recorded in ``account_operations``; this is research
bookkeeping, not trade execution or settlement.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from QUANTAXIS.QASU.desk.market_repository import NotFound, QueryError

COOKIE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{2,39}$')
CODE = re.compile(r'^(SH|SZ|BJ):([0-9]{6})$')
MODELS = ('backtest', 'realtime')
MAX_CASH = Decimal('1000000000')


class AccountConflict(RuntimeError):
    """The account already exists or the requested state is invalid."""


def money(value) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise QueryError('amount must be a number.')
    if not result.is_finite():
        raise QueryError('amount must be finite.')
    return result.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def price(value) -> Decimal:
    """Quantize a quote to 4 decimals so ETF prices such as 2.349 survive."""
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise QueryError('price must be a number.')
    if not result.is_finite():
        raise QueryError('price must be finite.')
    return result.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)


class AccountRepository:
    def __init__(self, database, realtime_database, *, environment: str):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError('explicit account environment required')
        self.database = database
        self.realtime_database = realtime_database
        self.environment = environment.strip()

    def _collection(self, model):
        if model == 'backtest':
            return self.database.history
        if model == 'realtime':
            return self.realtime_database.account
        raise QueryError('model must be backtest or realtime.')

    def _latest(self, model, cookie):
        collection = self._collection(model)
        if model == 'backtest':
            return collection.find_one({'account_cookie': cookie}, {'_id': 0},
                                       sort=[('trading_day', -1)], max_time_ms=15000)
        return collection.find_one({'account_cookie': cookie}, {'_id': 0}, max_time_ms=15000)

    def _today(self):
        return date.today().isoformat()

    def _now(self):
        return datetime.now(timezone.utc).isoformat()

    def list(self, model):
        collection = self._collection(model)
        if model == 'backtest':
            rows = collection.aggregate([
                {'$sort': {'trading_day': -1}},
                {'$group': {'_id': '$account_cookie', 'document': {'$first': '$$ROOT'}}},
                {'$sort': {'_id': 1}},
                {'$limit': 500},
            ], maxTimeMS=15000)
            items = []
            for row in rows:
                doc = row['document']
                items.append(self._summary(doc))
            return {'items': items, 'count': len(items)}
        rows = collection.find(
            {}, {'account_cookie': 1, 'accounts': 1, 'portfolio': 1, 'positions': 1,
                 'trading_day': 1, 'source': 1, 'updated_at': 1},
            max_time_ms=15000).limit(500)
        items = [self._summary(doc) for doc in rows if doc.get('account_cookie')]
        items.sort(key=lambda item: item['account_cookie'])
        return {'items': items, 'count': len(items)}

    def _summary(self, doc):
        accounts = doc.get('accounts') or {}
        positions = doc.get('positions') or {}
        return {
            'account_cookie': doc.get('account_cookie'),
            'portfolio': doc.get('portfolio'),
            'trading_day': doc.get('trading_day'),
            'balance': accounts.get('balance'),
            'available': accounts.get('available'),
            'market_value': accounts.get('market_value'),
            'positions': len(positions),
            'source': doc.get('source', 'manual'),
            'updated_at': doc.get('updated_at'),
        }

    def create(self, model, cookie, initial_cash, portfolio='QAPaperTrade'):
        if model not in MODELS:
            raise QueryError('model must be backtest or realtime.')
        if not isinstance(cookie, str) or not COOKIE.fullmatch(cookie):
            raise QueryError('cookie must be 3..40 letters, digits, "_" or "-".')
        cash = money(initial_cash)
        if cash <= 0 or cash > MAX_CASH:
            raise QueryError('initial cash must be in (0, 1000000000].')
        if not isinstance(portfolio, str) or not portfolio.strip() or len(portfolio) > 60:
            raise QueryError('portfolio must be 1..60 characters.')
        if self._latest(model, cookie) is not None:
            raise AccountConflict('account already exists in this model.')
        now = self._now()
        document = {
            'account_cookie': cookie,
            'password': '',
            'model': 'BACKTEST' if model == 'backtest' else 'REALTIME',
            'portfolio': portfolio.strip(),
            'broker_name': 'QAPaperTrading',
            'trading_day': self._today(),
            'status': 200,
            'source': 'desk_manual',
            'environment': self.environment,
            'created_at': now,
            'updated_at': now,
            'manual_cash': float(cash),
            'accounts': {
                'user_id': cookie, 'currency': 'CNY', 'pre_balance': float(cash),
                'deposit': float(cash), 'withdraw': 0.0, 'WithdrawQuota': 0.0,
                'close_profit': 0.0, 'commission': 0.0, 'premium': 0.0,
                'static_balance': float(cash), 'position_profit': 0.0,
                'float_profit': 0.0, 'balance': float(cash), 'margin': 0.0,
                'frozen_margin': 0.0, 'frozen_commission': 0.0, 'frozen_premium': 0.0,
                'available': float(cash), 'market_value': 0.0, 'risk_ratio': 0.0,
            },
            'positions': {}, 'trades': {}, 'orders': {}, 'event': {},
            'transfers': {}, 'banks': {}, 'frozen': {}, 'settlement': {},
        }
        collection = self._collection(model)
        if model == 'backtest':
            collection.insert_one(dict(document))
        else:
            collection.update_one({'account_cookie': cookie},
                                  {'$setOnInsert': document}, upsert=True)
        return self._summary(document)

    def account(self, model, cookie):
        doc = self._latest(model, cookie)
        if doc is None:
            raise NotFound('account not found.')
        return doc

    def detail(self, model, cookie):
        doc = self.account(model, cookie)
        return {
            'account': self._summary(doc),
            'cash': doc.get('manual_cash'),
            'positions': list((doc.get('positions') or {}).values()),
            'operations': list(self.database.account_operations.find(
                {'account_cookie': cookie, 'model': model}, {'_id': 0},
                max_time_ms=15000).sort('created_at', -1).limit(50)),
        }

    def _write_state(self, model, cookie, doc, cash, positions, accounts):
        collection = self._collection(model)
        market_value = sum(Decimal(str(item['quantity'])) * Decimal(str(item['last_price']))
                           for item in positions.values())
        balance = cash + market_value
        accounts.update({
            'balance': float(balance), 'available': float(cash),
            'static_balance': float(balance), 'market_value': float(market_value),
            'risk_ratio': 0.0 if balance == 0 else float(1 - cash / balance),
        })
        doc.update({
            'accounts': accounts, 'positions': positions, 'manual_cash': float(cash),
            'trading_day': self._today(), 'updated_at': self._now(),
            'source': doc.get('source', 'desk_manual'), 'environment': self.environment,
        })
        if model == 'backtest':
            collection.update_one(
                {'account_cookie': cookie, 'trading_day': doc['trading_day']},
                {'$set': doc}, upsert=True)
        else:
            collection.update_one({'account_cookie': cookie}, {'$set': doc}, upsert=True)
        return balance

    def _operation(self, model, cookie, kind, amount, balance, note, **extra):
        document = {
            'account_cookie': cookie, 'model': model, 'kind': kind,
            'amount': float(amount), 'balance_after': float(balance),
            'note': note, 'environment': self.environment, 'trading_day': self._today(),
            'created_at': self._now(),
        }
        document.update(extra)
        self.database.account_operations.insert_one(document)

    def funds(self, model, cookie, amount, note='manual adjustment'):
        doc = self.account(model, cookie)
        delta = money(amount)
        if delta == 0 or abs(delta) > MAX_CASH:
            raise QueryError('amount must be nonzero and within 1000000000.')
        cash = Decimal(str(doc.get('manual_cash', 0))) + delta
        if cash < 0:
            raise AccountConflict('withdrawal exceeds available cash.')
        positions = doc.get('positions') or {}
        accounts = dict(doc.get('accounts') or {})
        balance = self._write_state(model, cookie, doc, cash, positions, accounts)
        self._operation(model, cookie, 'deposit' if delta > 0 else 'withdraw',
                        abs(delta), balance, str(note)[:200])
        return {'account_cookie': cookie, 'cash': float(cash), 'balance': float(balance)}

    def position_operations(self, security_id, model=None, limit=200):
        if not isinstance(security_id, str) or not CODE.fullmatch(security_id):
            raise QueryError('security_id must be SH|SZ|BJ:NNNNNN.')
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            raise QueryError('limit must be an integer.')
        if not 1 <= limit <= 500:
            raise QueryError('limit must be 1..500.')
        query = {'security_id': security_id,
                 'kind': {'$in': ['position_open', 'position_close']}}
        if model in MODELS:
            query['model'] = model
        elif model not in (None, ''):
            raise QueryError('model must be backtest or realtime.')
        rows = list(self.database.account_operations.find(
            query, {'_id': 0}, max_time_ms=15000).sort('created_at', 1).limit(limit))
        return {'items': rows, 'count': len(rows)}

    def positions(self, model, cookie):
        doc = self.account(model, cookie)
        return {'items': list((doc.get('positions') or {}).values()),
                'count': len(doc.get('positions') or {})}

    def open_position(self, model, cookie, security_id, quantity, price, note='manual position',
                      fee=0.0):
        if not isinstance(security_id, str) or not CODE.fullmatch(security_id):
            raise QueryError('security_id must be SH|SZ|BJ:NNNNNN.')
        qty = Decimal(str(quantity))
        unit = money(price)
        fee_amount = money(fee)
        if qty <= 0 or qty != qty.to_integral_value():
            raise QueryError('quantity must be a positive integer.')
        if unit <= 0:
            raise QueryError('price must be positive.')
        if fee_amount < 0:
            raise QueryError('fee must not be negative.')
        doc = self.account(model, cookie)
        cash = Decimal(str(doc.get('manual_cash', 0)))
        cost = qty * unit
        if cost + fee_amount > cash:
            raise AccountConflict('insufficient cash for this position.')
        market, code = security_id.split(':')
        stock = self.database.stock_list.find_one(
            {'market': market, 'code': code}, {'name': 1}, max_time_ms=15000)
        display_name = (stock or {}).get('name') or security_id
        positions = dict(doc.get('positions') or {})
        existing = positions.get(security_id)
        if existing:
            old_qty = Decimal(str(existing['quantity']))
            total_qty = old_qty + qty
            average = ((old_qty * Decimal(str(existing['average_price']))) + cost) / total_qty
            existing.update(quantity=float(total_qty), name=display_name,
                            average_price=float(average.quantize(Decimal('0.0001'))))
        else:
            positions[security_id] = {
                'instrument_id': security_id, 'security_id': security_id,
                'code': security_id.split(':')[1], 'market': security_id.split(':')[0],
                'name': display_name, 'direction': 'BUY',
                'quantity': float(qty), 'today_quantity': 0.0, 'his_quantity': float(qty),
                'average_price': float(unit), 'open_price': float(unit),
                'last_price': float(unit), 'market_value': float(cost),
                'float_profit': 0.0, 'position_profit': 0.0, 'user_id': cookie,
                'updated_at': self._now(),
            }
        item = positions[security_id]
        item['last_price'] = float(unit)
        item['market_value'] = float(Decimal(str(item['quantity'])) * unit)
        cash -= cost + fee_amount
        accounts = dict(doc.get('accounts') or {})
        accounts['commission'] = float(Decimal(str(accounts.get('commission', 0))) + fee_amount)
        balance = self._write_state(model, cookie, doc, cash, positions, accounts)
        self._operation(model, cookie, 'position_open', cost, balance, str(note)[:200],
                        security_id=security_id, quantity=float(qty), price=float(unit),
                        fee=float(fee_amount))
        return {'account_cookie': cookie, 'cash': float(cash), 'balance': float(balance),
                'position': item, 'fee': float(fee_amount)}

    def import_positions(self, model, cookie, cash, positions,
                         portfolio='QAPaperTrade', note='期初持仓导入'):
        """Seed (or re-seed) an account from real cash and existing holdings.

        ``open_position`` moves cash and stores one price for both cost and
        mark, so it cannot record a real bookkeeping snapshot. Here the caller
        states the cash already on the account plus each holding's average cost
        and market price; cash is untouched, so balance, cost and unrealized
        P&L stay independent. Only accounts created by this method may be
        re-imported.
        """
        if model not in MODELS:
            raise QueryError('model must be backtest or realtime.')
        if not isinstance(cookie, str) or not COOKIE.fullmatch(cookie):
            raise QueryError('cookie must be 3..40 letters, digits, "_" or "-".')
        cash_amount = money(cash)
        if cash_amount < 0 or cash_amount > MAX_CASH:
            raise QueryError('cash must be in [0, 1000000000].')
        if not isinstance(portfolio, str) or not portfolio.strip() or len(portfolio) > 60:
            raise QueryError('portfolio must be 1..60 characters.')
        if not isinstance(positions, list) or not positions:
            raise QueryError('positions must be a non-empty list.')
        if len(positions) > 200:
            raise QueryError('positions must not exceed 200 items.')
        existing = self._latest(model, cookie)
        if existing is not None and existing.get('source') != 'desk_import':
            raise AccountConflict('account already exists and was not created by 期初导入.')

        now = self._now()
        built = {}
        market_value = Decimal('0')
        position_profit = Decimal('0')
        for raw in positions:
            if not isinstance(raw, dict):
                raise QueryError('each position must be an object.')
            security_id = raw.get('security_id')
            if not isinstance(security_id, str) or not CODE.fullmatch(security_id):
                raise QueryError('security_id must be SH|SZ|BJ:NNNNNN.')
            if security_id in built:
                raise QueryError(f'duplicate security_id {security_id}.')
            try:
                qty = Decimal(str(raw.get('quantity')))
            except (InvalidOperation, TypeError, ValueError):
                raise QueryError('quantity must be a positive integer.')
            if not qty.is_finite() or qty <= 0 or qty != qty.to_integral_value():
                raise QueryError('quantity must be a positive integer.')
            average = price(raw.get('average_price'))
            last = price(raw.get('last_price', raw.get('average_price')))
            if average <= 0 or last <= 0:
                raise QueryError('average_price and last_price must be positive.')
            market, code = security_id.split(':')
            stock = self.database.stock_list.find_one(
                {'market': market, 'code': code}, {'name': 1}, max_time_ms=15000)
            display_name = (stock or {}).get('name') or security_id
            value = money(qty * last)
            unrealized = money((last - average) * qty)
            market_value += value
            position_profit += unrealized
            built[security_id] = {
                'instrument_id': security_id, 'security_id': security_id,
                'code': code, 'market': market, 'name': display_name,
                'direction': 'BUY', 'quantity': float(qty), 'today_quantity': 0.0,
                'his_quantity': float(qty), 'average_price': float(average),
                'open_price': float(average), 'last_price': float(last),
                'market_value': float(value), 'float_profit': float(unrealized),
                'position_profit': float(unrealized), 'user_id': cookie,
                'updated_at': now,
            }

        balance = cash_amount + market_value
        accounts = {
            'user_id': cookie, 'currency': 'CNY', 'pre_balance': float(balance),
            'deposit': 0.0, 'withdraw': 0.0, 'WithdrawQuota': 0.0,
            'close_profit': 0.0, 'commission': 0.0, 'premium': 0.0,
            'static_balance': float(balance),
            'position_profit': float(position_profit),
            'float_profit': float(position_profit),
            'balance': float(balance), 'margin': 0.0, 'frozen_margin': 0.0,
            'frozen_commission': 0.0, 'frozen_premium': 0.0,
            'available': float(cash_amount), 'market_value': float(market_value),
            'risk_ratio': 0.0 if balance == 0 else float(1 - cash_amount / balance),
        }
        document = {
            'account_cookie': cookie, 'password': '',
            'model': 'BACKTEST' if model == 'backtest' else 'REALTIME',
            'portfolio': portfolio.strip(), 'broker_name': 'QAPaperTrading',
            'trading_day': self._today(), 'status': 200, 'source': 'desk_import',
            'environment': self.environment,
            'created_at': (existing or {}).get('created_at', now), 'updated_at': now,
            'manual_cash': float(cash_amount), 'accounts': accounts,
            'positions': built, 'trades': {}, 'orders': {}, 'event': {},
            'transfers': {}, 'banks': {}, 'frozen': {}, 'settlement': {},
        }
        selector = ({'account_cookie': cookie, 'trading_day': document['trading_day']}
                    if model == 'backtest' else {'account_cookie': cookie})
        self._collection(model).update_one(selector, {'$set': document}, upsert=True)
        self._operation(model, cookie, 'position_import', balance, balance,
                        str(note)[:200], cash=float(cash_amount),
                        market_value=float(market_value),
                        positions=[{'security_id': key, 'quantity': item['quantity'],
                                    'average_price': item['average_price'],
                                    'last_price': item['last_price']}
                                   for key, item in built.items()])
        return {'account_cookie': cookie, 'cash': float(cash_amount),
                'balance': float(balance), 'market_value': float(market_value),
                'position_profit': float(position_profit), 'positions': len(built)}

    def close_position(self, model, cookie, security_id, price=None, fee=0.0):
        doc = self.account(model, cookie)
        positions = dict(doc.get('positions') or {})
        item = positions.pop(security_id, None)
        if item is None:
            raise NotFound('position not found.')
        exit_price = money(price) if price is not None else money(item['last_price'])
        fee_amount = money(fee)
        if exit_price <= 0 or fee_amount < 0:
            raise QueryError('exit price must be positive and fee nonnegative.')
        proceeds = Decimal(str(item['quantity'])) * exit_price - fee_amount
        if proceeds < 0:
            raise AccountConflict('fees exceed sale proceeds.')
        cash = Decimal(str(doc.get('manual_cash', 0))) + proceeds
        accounts = dict(doc.get('accounts') or {})
        accounts['commission'] = float(Decimal(str(accounts.get('commission', 0))) + fee_amount)
        balance = self._write_state(model, cookie, doc, cash, positions, accounts)
        self._operation(model, cookie, 'position_close', proceeds, balance,
                        f'close {security_id}', security_id=security_id,
                        quantity=float(item['quantity']), price=float(exit_price),
                        fee=float(fee_amount))
        return {'account_cookie': cookie, 'cash': float(cash), 'balance': float(balance),
                'security_id': security_id, 'price': float(exit_price), 'fee': float(fee_amount)}

    def mark_positions(self, model, cookie, prices):
        """Mark open positions to the latest bars without creating trades."""
        if not isinstance(prices, dict):
            raise QueryError('prices must be a security->price mapping.')
        doc = self.account(model, cookie)
        positions = dict(doc.get('positions') or {})
        if not positions:
            return {'account_cookie': cookie, 'positions': 0}
        for security_id, item in positions.items():
            value = prices.get(security_id)
            if value is None:
                continue
            price = money(value)
            if price <= 0:
                continue
            qty = Decimal(str(item.get('quantity', 0)))
            average = Decimal(str(item.get('average_price', 0)))
            item['last_price'] = float(price)
            item['market_value'] = float(money(qty * price))
            item['float_profit'] = float(money((price - average) * qty))
            item['updated_at'] = self._now()
        cash = Decimal(str(doc.get('manual_cash', 0)))
        accounts = dict(doc.get('accounts') or {})
        balance = self._write_state(model, cookie, doc, cash, positions, accounts)
        return {'account_cookie': cookie, 'balance': float(balance),
                'positions': len(positions)}

    def held_securities(self, models=('backtest', 'realtime')):
        """Union of position security ids across selected account models."""
        wanted = tuple(models)
        ids = set()
        if 'backtest' in wanted:
            latest = {}
            for doc in self._collection('backtest').find(
                    {'positions': {'$exists': True, '$ne': {}}},
                    {'account_cookie': 1, 'positions': 1, 'trading_day': 1},
                    max_time_ms=15000):
                cookie = doc.get('account_cookie')
                if cookie and (cookie not in latest or
                               str(doc.get('trading_day') or '') > str(latest[cookie].get('trading_day') or '')):
                    latest[cookie] = doc
            for doc in latest.values():
                ids.update(str(item) for item in (doc.get('positions') or {}).keys())
        if 'realtime' in wanted:
            for doc in self.realtime_database.account.find(
                    {'positions': {'$exists': True, '$ne': {}}},
                    {'positions': 1}, max_time_ms=15000):
                ids.update(str(item) for item in (doc.get('positions') or {}).keys())
        return sorted(item for item in ids if CODE.fullmatch(item))
