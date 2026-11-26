"""Funnel paper-position tasks for the dedicated funnel_paper backtest account.

Research bookkeeping only: no real orders, no realtime gateway. Entry is a RAW
limit order at the converted plan price; take profit is a RAW sell limit; stop
loss is a trigger (market) order using completed 15-minute bars, with a daily
bar fallback when intraday bars are unavailable.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable
from uuid import uuid4
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')
COOKIE = 'funnel_paper'
INITIAL_CASH = '100000'
RISK_PCT = Decimal('0.01')
MAX_POSITION_PCT = Decimal('0.20')
COMMISSION_RATE = Decimal('0.0003')
MIN_COMMISSION = Decimal('5')
STAMP_RATE = Decimal('0.0005')
VALID_DAYS = 3
ACTIVE = ('pending_entry', 'open')

TASK_ID = 'pt_'


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def money(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('invalid money value') from exc
    if not result.is_finite():
        raise ValueError('money must be finite')
    return result.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def limit_ratio(security_id: str, name: str | None = None) -> float:
    upper = (name or '').upper()
    if 'ST' in upper:
        return 0.05 if not security_id.startswith(('SZ:300', 'SH:688', 'BJ:')) else 0.20
    if security_id.startswith('BJ:'):
        return 0.30
    if security_id.startswith(('SZ:300', 'SH:688')):
        return 0.20
    return 0.10


def commission(amount: Decimal) -> Decimal:
    return max(MIN_COMMISSION, money(amount * COMMISSION_RATE))


def sell_fee(amount: Decimal) -> Decimal:
    return money(commission(amount) + amount * STAMP_RATE)


class PaperPositionConflict(RuntimeError):
    pass


class FunnelPaperPositions:
    def __init__(self, database: Any, accounts: Any, *, environment: str = 'dev'):
        if database.name != 'quantaxis':
            raise ValueError('funnel paper positions must use the configured quantaxis database')
        self.db = database
        self.accounts = accounts
        self.environment = environment
        self.tasks = database.funnel_position_tasks

    def initialize(self) -> None:
        self.tasks.create_index([('run_id', 1), ('security_id', 1), ('account_cookie', 1)],
                                unique=True)
        self.tasks.create_index([('status', 1), ('account_cookie', 1)])
        self.tasks.create_index([('updated_at', -1)])

    def ensure_account(self) -> dict[str, Any]:
        try:
            return self.accounts.account('backtest', COOKIE)
        except Exception:
            try:
                return self.accounts.create('backtest', COOKIE, INITIAL_CASH, 'QAPaperTrade')
            except Exception:
                return self.accounts.account('backtest', COOKIE)

    def _run_and_candidate(self, run_id: str, security_id: str):
        run = self.db.funnel_scan_runs.find_one(
            {'run_id': run_id, 'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)
        if run is None or run.get('status') not in ('completed', 'partial'):
            raise PaperPositionConflict('only completed/partial runs can create positions')
        candidate = self.db.funnel_scan_candidates.find_one(
            {'run_id': run_id, 'environment': 'dev', 'security_id': security_id},
            {'_id': 0}, max_time_ms=15000)
        if candidate is None:
            raise PaperPositionConflict('candidate not found')
        if candidate.get('signal') not in ('buy', 'watch'):
            raise PaperPositionConflict('only buy/watch candidates can be added')
        return run, candidate

    def convert_plan(self, run: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        details = candidate.get('details') or {}
        plan = details.get('adjusted_price_plan') or {}
        if not plan or details.get('price_plan_adjustment') != 'qfq':
            raise PaperPositionConflict('candidate has no explicit QFQ price plan')
        as_of = str((run.get('parameters') or {}).get('as_of_date') or '')
        security_id = str(candidate.get('security_id') or '')
        market, code = security_id.split(':')
        raw_close = details.get('raw_close')
        qfq = self.db.stock_day_qfq.find_one(
            {'snapshot_id': 'dev-qfq-canonical', 'market': market, 'code': code, 'date': as_of},
            {'_id': 0, 'close': 1}, max_time_ms=15000)
        if raw_close is None or not qfq or not qfq.get('close'):
            raise PaperPositionConflict('raw/QFQ close unavailable for plan conversion')
        factor = float(raw_close) / float(qfq['close'])
        if factor <= 0:
            raise PaperPositionConflict('invalid QFQ conversion factor')
        try:
            entry = money(float(plan['entry_price']) * factor)
            stop = money(float(plan['stop_loss']) * factor)
            target = money(float(plan['target_price']) * factor)
        except (KeyError, TypeError, ValueError) as exc:
            raise PaperPositionConflict('candidate price plan is incomplete') from exc
        if not stop < entry < target:
            raise PaperPositionConflict('price plan must satisfy stop < entry < target')
        return {'entry_limit': float(entry), 'stop_price': float(stop),
                'target_price': float(target), 'factor': round(factor, 8),
                'plan_qfq': dict(plan), 'adjustment_anchor': as_of,
                'adjustment_method': 'qfq_to_raw_factor'}

    def _reserved(self, account_cookie: str) -> Decimal:
        total = Decimal('0')
        for row in self.tasks.find({'account_cookie': account_cookie, 'status': 'pending_entry'},
                                   {'reserved_cost': 1}, max_time_ms=15000):
            total += Decimal(str(row.get('reserved_cost') or 0))
        return total

    def size(self, account_cookie: str, entry: float, stop: float) -> dict[str, Any]:
        doc = self.accounts.account('backtest', account_cookie)
        accounts = doc.get('accounts') or {}
        equity = Decimal(str(accounts.get('balance') or 0))
        available = Decimal(str(accounts.get('available') or 0))
        reserved = self._reserved(account_cookie)
        entry_d, stop_d = Decimal(str(entry)), Decimal(str(stop))
        risk_per_share = entry_d - stop_d
        if risk_per_share <= 0:
            raise PaperPositionConflict('stop must be below entry')
        risk_amount = equity * RISK_PCT
        qty = int((risk_amount / risk_per_share / 100).to_integral_value(rounding=ROUND_FLOOR)) * 100
        max_value = equity * MAX_POSITION_PCT
        qty = min(qty, int((max_value / entry_d / 100).to_integral_value(rounding=ROUND_FLOOR)) * 100)
        qty = min(qty, int(((available - reserved) / entry_d / 100).to_integral_value(
            rounding=ROUND_FLOOR)) * 100)
        if qty < 100:
            raise PaperPositionConflict('insufficient cash/risk budget for one board lot')
        amount = entry_d * qty
        fee = commission(amount)
        return {'quantity': qty, 'estimated_cost': float(money(amount)),
                'estimated_fee': float(fee), 'risk_amount': float(money(risk_per_share * qty)),
                'equity': float(equity), 'available': float(available),
                'reserved_before': float(money(reserved))}

    def _decision_snapshot(self, run: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        """Bounded copy of the scan decision that created this position."""
        details = candidate.get('details') or {}
        scores = candidate.get('scores') or {}
        reasons = [str(value)[:400] for value in (candidate.get('reasons') or [])][:50]
        return {
            'run_id': candidate.get('run_id') or run.get('run_id'),
            'as_of_date': (run.get('parameters') or {}).get('as_of_date'),
            'signal_created_at': run.get('created_at'),
            'signal': candidate.get('signal'),
            'status': candidate.get('status'),
            'reasons': reasons,
            'scores': dict(scores) if isinstance(scores, dict) else {},
            'model_version': details.get('model_version'),
            'calibration_version': details.get('calibration_version'),
            'parameter_version': run.get('parameter_version'),
            'source_commit': run.get('source_commit'),
            'production_eligible': bool(candidate.get('production_eligible')),
            'capacity_pass': bool(candidate.get('capacity_pass')),
            'layers_passed': details.get('layers_passed'),
            'sector': candidate.get('sector'),
            'industry': details.get('industry'),
            'cycle_sector': details.get('cycle_sector'),
            'market_phase': details.get('market_phase'),
            'profile_type': candidate.get('profile_type') or details.get('profile_type'),
            'price_plan': dict(details.get('adjusted_price_plan') or {}),
            'adjustment_anchor': details.get('adjustment_anchor'),
            'raw_close': details.get('raw_close'),
            'pct_change': details.get('pct_change'),
        }

    def create_task(self, run_id: str, security_id: str, *,
                    account_cookie: str = COOKIE,
                    quantity: int | None = None) -> dict[str, Any]:
        if account_cookie != COOKIE:
            raise PaperPositionConflict('only the dedicated funnel_paper account is supported')
        run, candidate = self._run_and_candidate(run_id, security_id)
        if self.tasks.find_one({'run_id': run_id, 'security_id': security_id,
                                'account_cookie': account_cookie,
                                'status': {'$in': list(ACTIVE)}}, max_time_ms=15000):
            raise PaperPositionConflict('an active task already exists for this candidate')
        plan = self.convert_plan(run, candidate)
        sized = self.size(account_cookie, plan['entry_limit'], plan['stop_price'])
        qty = int(quantity) if quantity is not None else sized['quantity']
        if qty < 100 or qty % 100 != 0:
            raise PaperPositionConflict('quantity must be a positive board-lot multiple')
        amount = money(plan['entry_limit'] * qty)
        fee = commission(amount)
        task_id = TASK_ID + uuid4().hex
        task = {
            '_id': task_id, 'task_id': task_id,
            'environment': self.environment, 'account_cookie': account_cookie,
            'model': 'backtest', 'run_id': run_id, 'security_id': security_id,
            'name': candidate.get('name'), 'signal': candidate.get('signal'),
            'as_of_date': (run.get('parameters') or {}).get('as_of_date'),
            'status': 'pending_entry', 'quantity': qty,
            'entry_limit': plan['entry_limit'], 'stop_price': plan['stop_price'],
            'target_price': plan['target_price'], 'factor': plan['factor'],
            'plan_qfq': plan['plan_qfq'], 'adjustment_anchor': plan['adjustment_anchor'],
            'adjustment_method': plan['adjustment_method'],
            'decision': self._decision_snapshot(run, candidate),
            'valid_days': VALID_DAYS, 'risk_pct': float(RISK_PCT),
            'max_position_pct': float(MAX_POSITION_PCT),
            'reserved_cost': float(money(amount + fee)), 'estimated_fee': float(fee),
            'created_at': now(), 'updated_at': now(),
        }
        try:
            self.tasks.insert_one(task)
        except Exception as exc:
            raise PaperPositionConflict('task already exists') from exc
        task.pop('_id', None)
        return task

    def cancel(self, task_id: str) -> dict[str, Any]:
        row = self.tasks.find_one({'task_id': task_id}, {'_id': 0}, max_time_ms=15000)
        if row is None:
            raise PaperPositionConflict('task not found')
        if row.get('status') != 'pending_entry':
            raise PaperPositionConflict('only pending_entry tasks can be cancelled')
        self.tasks.update_one({'task_id': task_id, 'status': 'pending_entry'},
                              {'$set': {'status': 'cancelled', 'updated_at': now()}})
        return self.tasks.find_one({'task_id': task_id}, {'_id': 0})

    def list_tasks(self, *, run_id: str | None = None,
                   account_cookie: str = COOKIE,
                   limit: int = 200) -> list[dict[str, Any]]:
        criteria: dict[str, Any] = {'account_cookie': account_cookie}
        if run_id:
            criteria['run_id'] = run_id
        rows = list(self.tasks.find(criteria, {'_id': 0}, max_time_ms=15000)
                    .sort('created_at', -1).limit(max(1, min(limit, 500))))
        for row in rows:
            bar = self.db.stock_min.find_one(
                {'security_id': row.get('security_id'), 'type': '15min'},
                {'_id': 0, 'datetime': 1}, sort=[('datetime', -1)], max_time_ms=15000)
            row['last_bar_at'] = bar.get('datetime') if bar else None
            if not row.get('decision'):
                run = self.db.funnel_scan_runs.find_one(
                    {'run_id': row.get('run_id'), 'environment': self.environment},
                    {'_id': 0}, max_time_ms=15000)
                candidate = self.db.funnel_scan_candidates.find_one(
                    {'run_id': row.get('run_id'), 'environment': self.environment,
                     'security_id': row.get('security_id')},
                    {'_id': 0}, max_time_ms=15000)
                if run is not None and candidate is not None:
                    row['decision'] = self._decision_snapshot(run, candidate)
        return rows

    def _bars(self, security_id: str, start: str, end: str) -> list[dict[str, Any]]:
        rows = list(self.db.stock_min.find(
            {'security_id': security_id, 'type': '15min',
             'date': {'$gte': start, '$lte': end}},
            {'_id': 0, 'date': 1, 'datetime': 1, 'open': 1, 'high': 1, 'low': 1, 'close': 1},
            max_time_ms=15000).sort('datetime', 1))
        if rows:
            return rows
        daily = list(self.db.stock_day.find(
            {'security_id': security_id, 'date': {'$gte': start, '$lte': end}},
            {'_id': 0, 'date': 1, 'open': 1, 'high': 1, 'low': 1, 'close': 1},
            max_time_ms=15000).sort('date', 1))
        return [dict(row, datetime=str(row['date']) + ' 15:00') for row in daily]

    def _previous_raw_close(self, security_id: str, day: str) -> float | None:
        row = self.db.stock_day.find_one(
            {'security_id': security_id, 'date': {'$lt': day}},
            {'_id': 0, 'close': 1}, sort=[('date', -1)], max_time_ms=15000)
        return float(row['close']) if row and row.get('close') else None

    def _release_reservation(self, task_id: str) -> None:
        self.tasks.update_one({'task_id': task_id}, {'$set': {'reserved_cost': 0.0}})

    def _fill_entry(self, task: dict[str, Any], bar: dict[str, Any]) -> None:
        quantity = int(task['quantity'])
        limit = float(task['entry_limit'])
        raw_open = float(bar['open'])
        price = min(raw_open, limit)
        amount = money(price * quantity)
        fee = commission(amount)
        result = self.accounts.open_position(
            'backtest', task['account_cookie'], task['security_id'], quantity, price,
            note=f"funnel {task['run_id']}", fee=fee)
        self.tasks.update_one({'task_id': task['task_id']}, {'$set': {
            'status': 'open', 'entry_date': bar['date'], 'entry_price': price,
            'entry_fee': float(fee), 'entry_bar': bar.get('datetime'),
            'reserved_cost': 0.0, 'updated_at': now(),
        }})
        return result

    def _exit(self, task: dict[str, Any], bar: dict[str, Any], price: float,
              reason: str) -> dict[str, Any]:
        quantity = int(task['quantity'])
        amount = money(price * quantity)
        fee = sell_fee(amount)
        self.accounts.close_position(
            'backtest', task['account_cookie'], task['security_id'], price=price, fee=fee)
        entry = money(task.get('entry_price') or 0)
        gross = money((Decimal(str(price)) - entry) * quantity)
        net = money(gross - Decimal(str(task.get('entry_fee') or 0)) - fee)
        self.tasks.update_one({'task_id': task['task_id']}, {'$set': {
            'status': 'closed', 'exit_date': bar['date'], 'exit_price': price,
            'exit_reason': reason, 'exit_fee': float(fee), 'exit_bar': bar.get('datetime'),
            'realized_pnl': float(net), 'updated_at': now(),
        }})
        return self.tasks.find_one({'task_id': task['task_id']}, {'_id': 0})

    def monitor(self, account_cookie: str = COOKIE, *, today: str | None = None) -> dict[str, Any]:
        tasks = list(self.tasks.find({'account_cookie': account_cookie,
                                      'status': {'$in': list(ACTIVE)}}, {'_id': 0},
                                     max_time_ms=15000))
        closed = 0
        filled = 0
        blocked = 0
        for task in tasks:
            sid = task['security_id']
            start = str(task.get('as_of_date') or '') or str(task.get('created_at') or '')[:10]
            end = today or datetime.now(SHANGHAI).date().isoformat()
            bars = self._bars(sid, start, end)
            if task['status'] == 'pending_entry':
                filled_bar = None
                trading_dates = []
                created_local = datetime.fromisoformat(
                    str(task.get('created_at'))).astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M')
                for bar in bars:
                    if str(bar.get('datetime') or '') <= created_local:
                        continue
                    if bar['date'] > task.get('as_of_date', ''):
                        trading_dates.append(bar['date'])
                    if float(bar.get('low') or 0) <= float(task['entry_limit']):
                        filled_bar = bar
                        break
                if filled_bar is not None:
                    self._fill_entry(task, filled_bar)
                    filled += 1
                    continue
                if len(set(trading_dates)) >= int(task.get('valid_days') or VALID_DAYS):
                    self.tasks.update_one({'task_id': task['task_id']}, {'$set': {
                        'status': 'expired', 'reserved_cost': 0.0, 'updated_at': now()}})
                continue
            # open position: T+1 only
            for bar in bars:
                if bar['date'] <= str(task.get('entry_date') or ''):
                    continue
                stop = float(task['stop_price'])
                target = float(task['target_price'])
                open_price = float(bar.get('open') or 0)
                high = float(bar.get('high') or 0)
                low = float(bar.get('low') or 0)
                reason = price = None
                if open_price <= stop:
                    reason, price = 'stop_gap', open_price
                elif low <= stop:
                    reason, price = 'stop', stop
                elif open_price >= target:
                    reason, price = 'target_gap', open_price
                elif high >= target:
                    reason, price = 'target', target
                if reason in ('stop', 'stop_gap'):
                    previous = self._previous_raw_close(sid, bar['date'])
                    if (previous is not None and open_price <= previous * (1 - limit_ratio(sid, task.get('name')))
                            and high == low):
                        self.tasks.update_one({'task_id': task['task_id']}, {'$set': {
                            'blocked_reason': 'limit_down', 'updated_at': now()}})
                        blocked += 1
                        reason = price = None
                if reason:
                    self._exit(task, bar, price, reason)
                    closed += 1
                    break
            else:
                if bars:
                    last = bars[-1]
                    position_price = float(last.get('close') or 0)
                    if position_price > 0:
                        self.accounts.mark_positions(
                            'backtest', account_cookie, {sid: position_price})
        return {'account_cookie': account_cookie, 'checked': len(tasks),
                'filled': filled, 'closed': closed, 'blocked': blocked}

    def held_securities(self) -> list[str]:
        ids = set(self.accounts.held_securities(('backtest', 'realtime')))
        for row in self.tasks.find({'status': {'$in': list(ACTIVE)}}, {'security_id': 1},
                                   max_time_ms=15000):
            ids.add(str(row.get('security_id')))
        return sorted(item for item in ids if len(item.split(':')) == 2)
