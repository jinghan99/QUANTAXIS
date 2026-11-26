"""Persist and reload frozen funnel input snapshots in MongoDB.

The writer stores already-validated strategy contracts. It does not read market
data, run scoring or place orders. Stock documents are isolated under a
snapshot_id so research snapshots never overwrite shared market collections.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4


class SnapshotConflict(RuntimeError):
    pass


class InputSnapshotRepository:
    def __init__(
        self,
        database: Any,
        *,
        encode_context: Callable[[Any], dict[str, Any]],
        encode_market: Callable[[Any], dict[str, Any]],
        encode_stock: Callable[[Any], dict[str, Any]],
        decode_context: Callable[[dict[str, Any]], Any],
        decode_market: Callable[[dict[str, Any]], Any],
        decode_stock: Callable[[dict[str, Any]], Any],
    ):
        self.db = database
        self.encode_context = encode_context
        self.encode_market = encode_market
        self.encode_stock = encode_stock
        self.decode_context = decode_context
        self.decode_market = decode_market
        self.decode_stock = decode_stock

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def save(self, snapshot_id: str | None, context: Any, market: Any,
             stocks: list[Any], *, input_report: dict[str, Any] | None = None,
             parameter_version: str | None = None,
             parameter_hash: str | None = None,
             replace: bool = False) -> dict[str, Any]:
        snapshot_id = snapshot_id or f'snap_{uuid4().hex}'
        existing = self.db.funnel_input_snapshots.find_one({'_id': snapshot_id})
        if existing is not None and not replace:
            raise SnapshotConflict(f'input snapshot already exists: {snapshot_id}')
        meta = {
            '_id': snapshot_id,
            'status': 'ready',
            'as_of_date': context.as_of_date.isoformat(),
            'decision_time': context.decision_time.isoformat(),
            'universe_version': context.universe_version,
            'environment': context.environment,
            'strategy_id': context.strategy_id,
            'stock_count': len(stocks),
            'context': self.encode_context(context),
            'market': self.encode_market(market),
            'input_report': input_report or {},
            'parameter_version': parameter_version,
            'parameter_hash': parameter_hash,
            'created_at': self.now(),
        }
        self.db.funnel_input_snapshots.replace_one({'_id': snapshot_id}, meta, upsert=True)
        self.db.funnel_input_stocks.delete_many({'snapshot_id': snapshot_id})
        for stock in stocks:
            key = f'{snapshot_id}:{stock.security_id}'
            self.db.funnel_input_stocks.replace_one(
                {'_id': key},
                {'_id': key, 'snapshot_id': snapshot_id,
                 'security_id': stock.security_id,
                 'payload': self.encode_stock(stock)},
                upsert=True)
        return meta

    def meta(self, snapshot_id: str | None = None, as_of_date: str | None = None) -> dict[str, Any] | None:
        if snapshot_id:
            return self.db.funnel_input_snapshots.find_one({'_id': snapshot_id, 'status': 'ready'})
        if as_of_date:
            return self.db.funnel_input_snapshots.find_one(
                {'as_of_date': as_of_date, 'status': 'ready'},
                sort=[('created_at', -1)])
        return self.db.funnel_input_snapshots.find_one(
            {'status': 'ready'}, sort=[('created_at', -1)])

    def preflight(self, snapshot_id: str | None = None, as_of_date: str | None = None) -> dict[str, Any]:
        meta = self.meta(snapshot_id, as_of_date)
        if meta is None:
            return {'status': 'unavailable', 'ready': False,
                    'blocking_reasons': ['input snapshot not found']}
        count = int(meta.get('stock_count') or 0)
        return {
            'status': 'ready' if count >= 50 else 'unavailable',
            'ready': count >= 50,
            'snapshot_id': meta['_id'],
            'as_of_date': meta['as_of_date'],
            'decision_time': meta['decision_time'],
            'stock_count': count,
            'input_report': meta.get('input_report') or {},
            'parameter_version': meta.get('parameter_version'),
            'parameter_hash': meta.get('parameter_hash'),
            'components': [{'component': 'mongo_input_snapshot', 'status': 'stored',
                            'count': count}],
            'blocking_reasons': [] if count >= 50 else ['fewer than 50 snapshot stocks'],
        }

    def load(self, snapshot_id: str | None = None, as_of_date: str | None = None):
        meta = self.meta(snapshot_id, as_of_date)
        if meta is None:
            raise SnapshotConflict('input snapshot not found')
        rows = list(self.db.funnel_input_stocks.find(
            {'snapshot_id': meta['_id']}, {'payload': 1}))
        if len(rows) != int(meta.get('stock_count') or 0):
            raise SnapshotConflict(
                f'snapshot stock count mismatch: meta={meta.get("stock_count")} docs={len(rows)}')
        stocks = [self.decode_stock(row['payload']) for row in rows]
        return self.decode_context(meta['context']), self.decode_market(meta['market']), stocks, meta
