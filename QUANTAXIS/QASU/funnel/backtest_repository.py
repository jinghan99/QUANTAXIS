"""Idempotent persistence for funnel forward-outcome trades and summaries."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING

TRADE_KEY = ('run_id', 'security_id', 'horizon', 'entry_date', 'exit_date', 'cost_version')


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class BacktestRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('backtest data must use the configured quantaxis database')
        self.db = database
        self.trades_collection = database.funnel_backtest_trades
        self.runs_collection = database.funnel_backtest_runs

    def initialize(self) -> None:
        self.trades_collection.create_index([(field, ASCENDING) for field in TRADE_KEY], unique=True)
        self.trades_collection.create_index([('run_id', ASCENDING), ('signal', ASCENDING),
                                  ('horizon', ASCENDING), ('status', ASCENDING)])
        self.trades_collection.create_index([('as_of_date', DESCENDING), ('status', ASCENDING)])
        self.runs_collection.create_index([('created_at', DESCENDING)])
        self.runs_collection.create_index([('run_id', ASCENDING)])

    def upsert_trades(self, rows: Iterable[dict[str, Any]]) -> int:
        rows = list(rows)
        written = 0
        for row in rows:
            key = {field: row.get(field) for field in TRADE_KEY}
            self.trades_collection.update_one(
                key,
                {'$set': dict(row, updated_at=now()),
                 '$setOnInsert': {'created_at': now()}},
                upsert=True,
            )
            written += 1
        return written

    def trades(self, *, run_id: str | None = None, signal: str | None = None,
               horizon: int | None = None, start: str | None = None,
               end: str | None = None, status: str | None = None,
               limit: int = 200000) -> list[dict[str, Any]]:
        criteria: dict[str, Any] = {}
        if run_id:
            criteria['run_id'] = run_id
        if signal and signal != 'all':
            criteria['signal'] = signal
        if horizon is not None:
            criteria['horizon'] = int(horizon)
        if status:
            criteria['status'] = status
        if start or end:
            date_filter: dict[str, Any] = {}
            if start:
                date_filter['$gte'] = start
            if end:
                date_filter['$lte'] = end
            criteria['as_of_date'] = date_filter
        return list(self.trades_collection.find(criteria, {'_id': 0}, max_time_ms=15000)
                    .sort([('as_of_date', DESCENDING), ('run_id', ASCENDING),
                           ('signal', ASCENDING), ('horizon', ASCENDING)])
                    .limit(max(1, min(int(limit), 200000))))

    def record_refresh(self, summary: dict[str, Any]) -> str:
        run_id = 'bt_' + uuid4().hex
        self.runs_collection.insert_one(dict(summary, _id=run_id, created_at=now()))
        return run_id

    def latest_refresh(self) -> dict[str, Any] | None:
        return self.runs_collection.find_one({}, {'_id': 1, 'created_at': 1, 'summary': 1,
                                                  'scope': 1, 'matured_rows': 1},
                                  sort=[('created_at', DESCENDING)], max_time_ms=15000)
