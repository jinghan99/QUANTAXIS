"""Explicit dev research persistence; no reads from source market feeds or strategy calculation."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

TERMINAL = ('completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled')


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScanConflict(RuntimeError):
    pass


class ScanRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('configured quantaxis database required')
        self.db = database

    def initialize(self) -> None:
        """DDL/write operation. Called only by the explicitly enabled launcher."""
        self.db.funnel_scan_runs.create_index('active_key', unique=True,
                                             partialFilterExpression={'active_key': {'$exists': True}})
        self.db.funnel_scan_runs.create_index([('environment', ASCENDING), ('created_at', DESCENDING)])
        self.db.funnel_scan_candidates.create_index([('run_id', ASCENDING), ('security_id', ASCENDING)], unique=True)

    def create(self, task: dict[str, Any]) -> None:
        try:
            self.db.funnel_scan_runs.insert_one(dict(task, active_key='dev:funnel'))
        except DuplicateKeyError as exc:
            raise ScanConflict('A dev funnel scan is already active; inspect or cancel it first.') from exc

    def update(self, run_id: str, *, terminal: bool = False, **fields: Any) -> None:
        update = {'$set': dict(fields, updated_at=now())}
        if terminal:
            update['$unset'] = {'active_key': ''}
        self.db.funnel_scan_runs.update_one({'_id': run_id, 'environment': 'dev'}, update)

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.funnel_scan_runs.find_one({'_id': run_id, 'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)

    def runs(self) -> list[dict[str, Any]]:
        return list(self.db.funnel_scan_runs.find({'environment': 'dev'}, {'_id': 0}, max_time_ms=15000)
                    .sort('created_at', DESCENDING).limit(20))

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        self.db.funnel_scan_runs.update_one(
            {'_id': run_id, 'environment': 'dev', 'status': {'$nin': list(TERMINAL)}},
            {'$set': {'cancel_requested': True, 'updated_at': now()}})
        return self.run(run_id)

    def save_result(self, run_id: str, result: dict[str, Any]) -> None:
        from pymongo import UpdateOne
        rows = result.get('candidates', [])
        for offset in range(0, len(rows), 100):
            batch = rows[offset:offset + 100]
            self.db.funnel_scan_candidates.bulk_write([
                UpdateOne({'run_id': run_id, 'security_id': row['security_id']},
                          {'$setOnInsert': dict(row, run_id=run_id, environment='dev')}, upsert=True)
                for row in batch
            ], ordered=True)
        summary = {key: value for key, value in result.items() if key != 'candidates'}
        self.update(run_id, terminal=True, result=summary, status=result['status'],
                    phase='finished', processed=len(rows), total=len(rows), finished_at=now())

    def candidates(self, run_id: str, offset: int, limit: int) -> list[dict[str, Any]]:
        return list(self.db.funnel_scan_candidates.find({'run_id': run_id, 'environment': 'dev'}, {'_id': 0},
                    max_time_ms=15000).sort([('scores.final_rank', DESCENDING), ('security_id', ASCENDING)])
                    .skip(offset).limit(limit))
