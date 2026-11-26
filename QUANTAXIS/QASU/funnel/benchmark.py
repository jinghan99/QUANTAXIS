"""Persist Tencent benchmark daily bars in MongoDB."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING


class BenchmarkRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('benchmark data must use the configured quantaxis database')
        self.db = database

    def initialize(self) -> None:
        self.db.funnel_benchmark_klines.create_index(
            [('benchmark_id', ASCENDING), ('bar_time', ASCENDING)], unique=True)
        self.db.funnel_benchmark_klines.create_index(
            [('benchmark_id', ASCENDING), ('bar_time', DESCENDING)])
        self.db.funnel_benchmark_runs.create_index([('created_at', ASCENDING)])

    def save(self, bars: Iterable[Any], *, source: str, observed_at: str,
             source_quality: str = 'ok', run_id: str | None = None) -> dict[str, Any]:
        bars = list(bars)
        if not bars:
            raise ValueError('no benchmark bars to save')
        run_id = run_id or f'bm_{uuid4().hex}'
        now = datetime.now(timezone.utc).isoformat()
        benchmark_ids = set()
        for row in bars:
            item = row.to_dict() if hasattr(row, 'to_dict') else dict(row)
            benchmark_id = str(item['benchmark_id'])
            bar_time = str(item['bar_time'])
            if not benchmark_id or not bar_time:
                raise ValueError('benchmark bar requires benchmark_id and bar_time')
            benchmark_ids.add(benchmark_id)
            self.db.funnel_benchmark_klines.update_one(
                {'benchmark_id': benchmark_id, 'bar_time': bar_time},
                {'$set': {
                    **item, 'source': source, 'source_quality': source_quality,
                    'run_id': run_id, 'ingested_at': now,
                }},
                upsert=True)
        receipt = {
            '_id': run_id, 'source': source, 'observed_at': observed_at,
            'status': 'completed', 'source_quality': source_quality,
            'benchmarks': sorted(benchmark_ids), 'saved_count': len(bars),
            'created_at': now,
        }
        self.db.funnel_benchmark_runs.replace_one({'_id': run_id}, receipt, upsert=True)
        return receipt

    def bars(self, benchmark_id: str, *, end_date: str | None = None,
             limit: int = 21) -> list[dict[str, Any]]:
        query: dict[str, Any] = {'benchmark_id': benchmark_id}
        if end_date:
            query['bar_time'] = {'$lte': end_date}
        rows = list(self.db.funnel_benchmark_klines.find(
            query, {'_id': 0}, max_time_ms=15000).sort('bar_time', DESCENDING).limit(limit))
        return list(reversed(rows))

    def latest(self, benchmark_id: str) -> dict[str, Any] | None:
        return self.db.funnel_benchmark_klines.find_one(
            {'benchmark_id': benchmark_id}, {'_id': 0}, sort=[('bar_time', DESCENDING)])

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.funnel_benchmark_runs.find_one({'_id': run_id})
