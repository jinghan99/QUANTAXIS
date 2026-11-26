"""Funnel paper-position task lifecycle tests with a fake account ledger."""
import unittest
from decimal import Decimal

try:
    import mongomock
except ImportError:  # optional test dependency
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

PAPER = component(load_funnel_packages(('QASU',)), 'QASU', 'paper_positions')
AS_OF = '2026-11-09'
RUN_ID = 'r' * 32
SECURITY = 'SH:600018'


class FakeAccounts:
    def __init__(self, cash=100000.0):
        self.cash = cash
        self.positions = {}
        self.operations = []

    def create(self, model, cookie, initial_cash, portfolio='QAPaperTrade'):
        self.cash = float(initial_cash)
        return self.account(model, cookie)

    def account(self, model, cookie):
        return {'account_cookie': cookie, 'manual_cash': self.cash,
                'accounts': {'balance': self.cash, 'available': self.cash},
                'positions': self.positions}

    def open_position(self, model, cookie, security_id, quantity, price, note='', fee=0.0):
        cost = Decimal(str(quantity)) * Decimal(str(price))
        self.cash -= float(cost) + float(fee)
        self.positions[security_id] = {
            'security_id': security_id, 'quantity': float(quantity),
            'average_price': float(price), 'last_price': float(price),
            'market_value': float(cost), 'float_profit': 0.0,
        }
        self.operations.append(('open', security_id, float(price), float(fee)))
        return {'account_cookie': cookie, 'cash': self.cash, 'position': self.positions[security_id]}

    def close_position(self, model, cookie, security_id, price=None, fee=0.0):
        item = self.positions.pop(security_id)
        proceeds = Decimal(str(item['quantity'])) * Decimal(str(price)) - Decimal(str(fee))
        self.cash += float(proceeds)
        self.operations.append(('close', security_id, float(price), float(fee)))
        return {'account_cookie': cookie, 'cash': self.cash}

    def mark_positions(self, model, cookie, prices):
        for security_id, price in prices.items():
            item = self.positions.get(security_id)
            if item:
                item['last_price'] = float(price)
                item['market_value'] = float(Decimal(str(item['quantity'])) * Decimal(str(price)))
        return {'account_cookie': cookie}

    def held_securities(self, models=('backtest', 'realtime')):
        return sorted(self.positions)


def seed(db):
    db.stock_day_qfq.insert_one({
        'snapshot_id': 'dev-qfq-canonical', 'security_id': SECURITY,
        'market': 'SH', 'code': '600018', 'date': AS_OF, 'close': 5.75})
    db.funnel_scan_runs.insert_one({
        'run_id': RUN_ID, 'environment': 'dev', 'status': 'partial',
        'parameters': {'as_of_date': AS_OF}, 'result': {}})
    db.funnel_scan_candidates.insert_one({
        'run_id': RUN_ID, 'environment': 'dev', 'security_id': SECURITY,
        'name': '上港集团', 'signal': 'buy', 'status': 'evaluated',
        'capacity_pass': True, 'production_eligible': False, 'profile_type': 'strong',
        'sector': 'QFII重仓', 'reasons': ['buy_eligible', 'MACD多头 | 均线多头排列'],
        'scores': {'total': 62.4, 'technical': 93.2, 'probability': 64.02},
        'details': {'adjusted_price_plan': {'entry_price': 5.66, 'stop_loss': 5.39,
                                            'target_price': 6.46},
                    'price_plan_adjustment': 'qfq', 'raw_close': 5.75,
                    'model_version': 'xgb_test', 'calibration_version': 'uncalibrated',
                    'layers_passed': 3, 'industry': '水上运输业',
                    'market_phase': 'early_cycle', 'adjustment_anchor': AS_OF}})


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class PaperPositionTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        seed(self.db)
        self.accounts = FakeAccounts()
        self.service = PAPER.FunnelPaperPositions(self.db, self.accounts)
        self.service.initialize()
        self.service.ensure_account()

    def test_create_task_converts_plan_and_sizes(self):
        task = self.service.create_task(RUN_ID, SECURITY)
        self.assertEqual(task['status'], 'pending_entry')
        self.assertEqual(task['account_cookie'], 'funnel_paper')
        self.assertAlmostEqual(task['entry_limit'], 5.66)
        self.assertAlmostEqual(task['stop_price'], 5.39)
        self.assertAlmostEqual(task['target_price'], 6.46)
        self.assertGreaterEqual(task['quantity'], 100)
        self.assertEqual(task['quantity'] % 100, 0)

    def test_decision_snapshot_is_stored_and_enriched_on_read(self):
        task = self.service.create_task(RUN_ID, SECURITY)
        self.assertIn('buy_eligible', task['decision']['reasons'])
        self.assertEqual(task['decision']['scores']['total'], 62.4)
        self.assertEqual(task['decision']['model_version'], 'xgb_test')
        self.assertFalse(task['decision']['production_eligible'])
        self.db.funnel_position_tasks.update_one(
            {'task_id': task['task_id']}, {'$unset': {'decision': ''}})
        rows = self.service.list_tasks()
        row = next(item for item in rows if item['task_id'] == task['task_id'])
        self.assertIn('MACD多头', ' '.join(row['decision']['reasons']))
        self.assertEqual(row['decision']['layers_passed'], 3)

    def test_entry_limit_fills_at_best_price_and_t1_target_closes(self):
        task = self.service.create_task(RUN_ID, SECURITY)
        self.db.funnel_position_tasks.update_one(
            {'task_id': task['task_id']},
            {'$set': {'created_at': '2026-11-09T08:00:00+00:00'}})
        self.db.stock_min.insert_one({
            'security_id': SECURITY, 'type': '15min', 'date': '2026-11-10',
            'datetime': '2026-11-10 09:45', 'open': 5.70, 'high': 5.72,
            'low': 5.60, 'close': 5.65})
        result = self.service.monitor(today='2026-11-10')
        self.assertEqual(result['filled'], 1)
        row = self.db.funnel_position_tasks.find_one({'task_id': task['task_id']})
        self.assertEqual(row['status'], 'open')
        self.assertAlmostEqual(row['entry_price'], 5.66)
        self.assertIn(SECURITY, self.accounts.positions)
        self.db.stock_min.insert_one({
            'security_id': SECURITY, 'type': '15min', 'date': '2026-11-10',
            'datetime': '2026-11-10 10:00', 'open': 6.50, 'high': 6.52,
            'low': 6.48, 'close': 6.50})
        # simulate next trading day for T+1 exit
        self.db.stock_min.update_many(
            {'security_id': SECURITY, 'datetime': {'$gt': '2026-11-10 09:45'}},
            {'$set': {'date': '2026-11-11', 'datetime': '2026-11-11 10:00'}})
        result = self.service.monitor(today='2026-11-11')
        self.assertEqual(result['closed'], 1)
        row = self.db.funnel_position_tasks.find_one({'task_id': task['task_id']})
        self.assertEqual(row['status'], 'closed')
        self.assertEqual(row['exit_reason'], 'target_gap')
        self.assertNotIn(SECURITY, self.accounts.positions)


if __name__ == '__main__':
    unittest.main()
