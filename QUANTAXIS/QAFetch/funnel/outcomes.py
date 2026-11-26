"""Read-only forward outcome bars for funnel research signals.

The shared ``stock_day`` collection is the executable RAW price source and
``stock_day_qfq`` (canonical snapshot) supplies adjusted returns.  No writes,
collection or strategy calculation happen here.
"""
from __future__ import annotations

from datetime import date
from typing import Any

DEFAULT_QFQ_SNAPSHOT = 'dev-qfq-canonical'
DEFAULT_BENCHMARK = 'tencent:sh_comp'


class OutcomeSource:
    def __init__(self, database: Any, *, environment: str = 'dev',
                 qfq_snapshot_id: str = DEFAULT_QFQ_SNAPSHOT,
                 benchmark_id: str = DEFAULT_BENCHMARK):
        if database.name != 'quantaxis':
            raise ValueError('outcome data must use the configured quantaxis database')
        self.db = database
        self.environment = environment
        self.qfq_snapshot_id = qfq_snapshot_id
        self.benchmark_id = benchmark_id
        self._latest: str | None = None
        self._calendar: list[str] | None = None

    def latest_market_date(self) -> str:
        if self._latest is None:
            row = self.db.stock_day.find_one({}, {'_id': 0, 'date': 1},
                                            sort=[('date', -1)], max_time_ms=15000)
            if not row or not row.get('date'):
                raise ValueError('stock_day has no market date')
            self._latest = str(row['date'])
        return self._latest

    def calendar(self, start: str, end: str) -> list[str]:
        if self._calendar is None:
            self._calendar = sorted({
                str(row['date']) for row in self.db.trading_calendar_days.find(
                    {'environment': self.environment, 'market': 'SH'},
                    {'_id': 0, 'date': 1}, max_time_ms=15000)
                if row.get('date')
            })
        return [day for day in self._calendar if start <= day <= end]

    def bars(self, security_id: str, start: str, end: str) -> dict[str, dict[str, Any]]:
        if security_id.count(':') != 1:
            raise ValueError('security_id must be MARKET:CODE')
        market, code = security_id.split(':')
        raw = {
            str(row['date']): row for row in self.db.stock_day.find(
                {'market': market, 'code': code, 'date': {'$gte': start, '$lte': end}},
                {'_id': 0, 'date': 1, 'open': 1, 'close': 1, 'vol': 1},
                max_time_ms=15000)
        }
        qfq = {
            str(row['date']): row for row in self.db.stock_day_qfq.find(
                {'snapshot_id': self.qfq_snapshot_id, 'market': market, 'code': code,
                 'date': {'$gte': start, '$lte': end}},
                {'_id': 0, 'date': 1, 'open': 1, 'close': 1}, max_time_ms=15000)
        }
        result: dict[str, dict[str, Any]] = {}
        for day in set(raw) | set(qfq):
            item: dict[str, Any] = {}
            if day in raw:
                item.update(raw_open=raw[day].get('open'), raw_close=raw[day].get('close'),
                            raw_vol=raw[day].get('vol'))
            if day in qfq:
                item.update(qfq_open=qfq[day].get('open'), qfq_close=qfq[day].get('close'))
            result[day] = item
        return result

    def benchmark(self, start: str, end: str) -> dict[str, float]:
        rows = self.db.funnel_benchmark_klines.find(
            {'benchmark_id': self.benchmark_id, 'bar_time': {'$gte': start, '$lte': end}},
            {'_id': 0, 'bar_time': 1, 'close': 1}, max_time_ms=15000)
        return {str(row['bar_time']): float(row['close']) for row in rows
                if row.get('bar_time') and row.get('close') is not None}
