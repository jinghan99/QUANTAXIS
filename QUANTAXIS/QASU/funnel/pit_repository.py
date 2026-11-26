"""Persistence for strict-PIT audit receipts."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PitAuditRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('PIT audits must use the configured quantaxis database')
        self.db = database
        self.collection = database.funnel_pit_audits

    def initialize(self) -> None:
        self.collection.create_index(
            [('run_id', ASCENDING), ('as_of_date', ASCENDING)], unique=True)
        self.collection.create_index([('as_of_date', DESCENDING), ('audited_at', DESCENDING)])

    def upsert(self, audit: dict[str, Any]) -> dict[str, Any]:
        key = {'run_id': audit.get('run_id'), 'as_of_date': audit.get('as_of_date')}
        document = dict(audit, created_at=now(), audited_at=audit.get('audited_at') or now())
        self.collection.update_one(key, {'$set': document}, upsert=True)
        return document

    def latest(self, run_id: str | None = None, as_of_date: str | None = None) -> dict[str, Any] | None:
        criteria: dict[str, Any] = {}
        if run_id is not None:
            criteria['run_id'] = run_id
        if as_of_date is not None:
            criteria['as_of_date'] = as_of_date
        return self.collection.find_one(criteria, {'_id': 0},
                                        sort=[('audited_at', DESCENDING)], max_time_ms=15000)
