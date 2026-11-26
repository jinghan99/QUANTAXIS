"""Persist TDX financial reports in MongoDB."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING


class FinancialRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('financial data must use the configured quantaxis database')
        self.db = database

    def initialize(self) -> None:
        self.db.funnel_financial_reports.create_index(
            [('security_id', ASCENDING), ('report_date', ASCENDING), ('source', ASCENDING)],
            unique=True)
        self.db.funnel_financial_reports.create_index(
            [('security_id', ASCENDING), ('report_date', DESCENDING)])
        self.db.funnel_financial_reports.create_index(
            [('security_id', ASCENDING), ('publish_date_estimate', DESCENDING)])
        self.db.funnel_financial_runs.create_index([('created_at', ASCENDING)])

    def save(self, reports: Iterable[Any], *, source: str, observed_at: str,
             source_quality: str = 'ok', run_id: str | None = None) -> dict[str, Any]:
        reports = list(reports)
        if not reports:
            raise ValueError('no financial reports to save')
        run_id = run_id or f'fin_{uuid4().hex}'
        now = datetime.now(timezone.utc).isoformat()
        report_dates = set()
        for row in reports:
            item = row.to_dict() if hasattr(row, 'to_dict') else dict(row)
            security_id = str(item['security_id'])
            report_date = str(item['report_date'])
            if not security_id or not report_date:
                raise ValueError('financial report requires security_id and report_date')
            report_dates.add(report_date)
            self.db.funnel_financial_reports.update_one(
                {'security_id': security_id, 'report_date': report_date,
                 'source': source},
                {'$set': {
                    **item, 'source': source, 'source_quality': source_quality,
                    'run_id': run_id, 'ingested_at': now,
                }},
                upsert=True)
        receipt = {
            '_id': run_id, 'source': source, 'observed_at': observed_at,
            'status': 'completed', 'source_quality': source_quality,
            'saved_count': len(reports), 'report_dates': sorted(report_dates),
            'created_at': now,
        }
        self.db.funnel_financial_runs.replace_one({'_id': run_id}, receipt, upsert=True)
        return receipt

    def reports(self, security_id: str, *, as_of_date: str,
                limit: int = 8) -> list[dict[str, Any]]:
        query = {'security_id': security_id,
                 'publish_date_estimate': {'$lte': as_of_date}}
        rows = list(self.db.funnel_financial_reports.find(
            query, {'_id': 0}, max_time_ms=15000)
            .sort('report_date', DESCENDING).limit(limit))
        result = []
        seen = set()
        for row in rows:
            report_date = row['report_date']
            if report_date in seen:
                continue
            seen.add(report_date)
            item = dict(row)
            item['publish_date'] = item.get('publish_date') or item.get(
                'publish_date_estimate')
            result.append(item)
        return result

    def latest(self, security_id: str) -> dict[str, Any] | None:
        return self.db.funnel_financial_reports.find_one(
            {'security_id': security_id}, {'_id': 0},
            sort=[('report_date', DESCENDING)])

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.funnel_financial_runs.find_one({'_id': run_id})
