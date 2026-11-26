"""Read-only training data loading from the isolated Mongo funnel bar layer."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pandas as pd

from .mongo_source import MongoSourceError

COLUMNS = ('security_id', 'date', 'open', 'high', 'low', 'close', 'volume', 'amount')


class FunnelTrainingSource:
    """Loads snapshot-bound QFQ bars, never shared stock_day or PostgreSQL."""

    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('training data must use the configured quantaxis database')
        self.db = database

    def snapshot(self, as_of_date: str, snapshot_id: str | None = None) -> dict[str, Any]:
        if snapshot_id:
            task = self.db.funnel_bar_snapshots.find_one({'_id': snapshot_id})
            if task is None:
                raise MongoSourceError(f'funnel bar snapshot not found: {snapshot_id}')
            return task
        task = self.db.funnel_bar_snapshots.find_one(
            {'as_of_date': as_of_date, 'status': {'$in': ['completed', 'partial']},
             'security_count': {'$gte': 50}},
            sort=[('created_at', -1)], max_time_ms=15000)
        if task is None:
            raise MongoSourceError(f'no completed/partial funnel bar snapshot for {as_of_date}')
        return task

    def latest_date_before(self, snapshot_id: str, as_of_date: str) -> str:
        row = self.db.funnel_bars.find_one(
            {'snapshot_id': snapshot_id, 'adjustment': 'qfq', 'date': {'$lt': as_of_date}},
            {'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        if row is None:
            raise MongoSourceError(f'no QFQ bars before {as_of_date}')
        return str(row['date'])

    def load_frame(self, snapshot_id: str, *, end_date: str, limit: int = 0,
                   min_bars: int = 220) -> pd.DataFrame:
        base: dict[str, Any] = {
            'snapshot_id': snapshot_id, 'adjustment': 'qfq',
            'date': {'$lte': end_date},
        }
        if limit > 0:
            ids = [row['security_id'] for row in self.db.funnel_bars.find(
                {'snapshot_id': snapshot_id, 'adjustment': 'qfq', 'date': end_date},
                {'security_id': 1, 'amount': 1}, max_time_ms=30000)
                .sort('amount', -1).limit(int(limit))]
        else:
            ids = list(self.db.funnel_bars.distinct(
                'security_id', {'snapshot_id': snapshot_id, 'adjustment': 'qfq',
                                'date': {'$lte': end_date}}))
        ids = sorted({str(value) for value in ids if value})
        if not ids:
            raise MongoSourceError('training frame is empty')
        projection = {'_id': 0, 'security_id': 1, 'date': 1, 'open': 1, 'high': 1,
                      'low': 1, 'close': 1, 'vol': 1, 'amount': 1}
        pieces: list[pd.DataFrame] = []
        for offset in range(0, len(ids), 400):
            batch = ids[offset:offset + 400]
            query = dict(base, security_id={'$in': batch})
            rows = list(self.db.funnel_bars.find(query, projection, max_time_ms=120000))
            if rows:
                pieces.append(pd.DataFrame(rows))
        if not pieces:
            raise MongoSourceError('training frame is empty')
        frame = pd.concat(pieces, ignore_index=True)
        frame = frame.rename(columns={'vol': 'volume'})
        required = set(COLUMNS)
        if not required.issubset(frame.columns):
            raise MongoSourceError('training bars miss required OHLCV columns')
        frame = frame[list(COLUMNS)].copy()
        for column in ('open', 'high', 'low', 'close', 'volume', 'amount'):
            frame[column] = pd.to_numeric(frame[column], errors='coerce')
        frame = frame.dropna(subset=['open', 'high', 'low', 'close', 'volume', 'amount'])
        frame = frame[(frame[['open', 'high', 'low', 'close']] > 0).all(axis=1)]
        frame = frame[(frame['high'] >= frame[['open', 'close', 'low']].max(axis=1))
                      & (frame['low'] <= frame[['open', 'close', 'high']].min(axis=1))]
        frame = frame[(frame['volume'] >= 0) & (frame['amount'] >= 0)]
        counts = frame.groupby('security_id')['date'].nunique()
        keep = set(counts[counts >= int(min_bars)].index)
        frame = frame[frame['security_id'].isin(keep)]
        if frame.empty:
            raise MongoSourceError(f'no security has at least {min_bars} usable bars')
        frame['date'] = pd.to_datetime(frame['date']).dt.date
        frame = frame.sort_values(['security_id', 'date']).reset_index(drop=True)
        return frame

    def distinct_dates(self, snapshot_id: str, *, end_date: str) -> list[str]:
        dates = self.db.funnel_bars.distinct(
            'date', {'snapshot_id': snapshot_id, 'adjustment': 'qfq',
                     'date': {'$lte': end_date}})
        return sorted(str(value) for value in dates)
