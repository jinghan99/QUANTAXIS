"""Persist Sina board definitions and as-of membership snapshots in MongoDB.

The repository never drops collections and never touches shared market bars.
A run is a complete current-membership snapshot for the selected board types;
rows absent from a newer run are marked inactive instead of being mixed into the
new snapshot.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Iterable
from uuid import uuid4

from pymongo import ASCENDING


class BoardDataRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('board data must use the configured quantaxis database')
        self.db = database

    def initialize(self) -> None:
        self.db.funnel_board_definitions.create_index(
            [('board_name', ASCENDING), ('board_type', ASCENDING)])
        self.db.funnel_board_definitions.create_index([('source', ASCENDING)])
        self.db.funnel_board_memberships.create_index(
            [('as_of_date', ASCENDING), ('board_id', ASCENDING), ('security_id', ASCENDING)],
            unique=True)
        self.db.funnel_board_memberships.create_index(
            [('as_of_date', ASCENDING), ('security_id', ASCENDING)])
        self.db.funnel_board_memberships.create_index(
            [('board_id', ASCENDING), ('as_of_date', ASCENDING)])
        self.db.funnel_board_data_runs.create_index([('created_at', ASCENDING)])

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _membership_id(as_of_date: str, board_id: str, security_id: str) -> str:
        return sha256(f'{as_of_date}|{board_id}|{security_id}'.encode('utf-8')).hexdigest()

    def save(self, definitions: Iterable[Any], memberships: Iterable[Any], *,
             source: str, as_of_date: str, observed_at: str,
             source_quality: str = 'ok', run_id: str | None = None,
             errors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        definitions = list(definitions)
        memberships = list(memberships)
        if not definitions:
            raise ValueError('no board definitions to save')
        if not memberships:
            raise ValueError('no board memberships to save')
        run_id = run_id or f'bd_{uuid4().hex}'
        now = self._now()
        definition_count = 0
        for row in definitions:
            item = row.to_dict() if hasattr(row, 'to_dict') else dict(row)
            board_id = str(item['board_id'])
            if not board_id or not item.get('board_name'):
                raise ValueError('board definition requires board_id and board_name')
            self.db.funnel_board_definitions.update_one(
                {'_id': board_id},
                {'$set': {
                    **item, 'active': True, 'run_id': run_id,
                    'source_quality': source_quality,
                    'ingested_at': now,
                }},
                upsert=True)
            definition_count += 1
        membership_count = 0
        board_types = sorted({str((row.to_dict() if hasattr(row, 'to_dict') else row)['board_type'])
                              for row in definitions if row})
        for row in memberships:
            item = row.to_dict() if hasattr(row, 'to_dict') else dict(row)
            board_id = str(item['board_id'])
            security_id = str(item['security_id'])
            if item.get('as_of_date') != as_of_date:
                raise ValueError(
                    f'membership as_of_date {item.get("as_of_date")!r} '
                    f'differs from run as_of_date {as_of_date!r}')
            key = self._membership_id(as_of_date, board_id, security_id)
            self.db.funnel_board_memberships.update_one(
                {'_id': key},
                {'$set': {
                    **item, 'run_id': run_id, 'active': True,
                    'source_quality': source_quality,
                    'ingested_at': now,
                }},
                upsert=True)
            membership_count += 1
        stale = {'as_of_date': as_of_date, 'board_type': {'$in': board_types},
                 'run_id': {'$ne': run_id}}
        self.db.funnel_board_memberships.update_many(
            stale, {'$set': {'active': False, 'superseded_by': run_id,
                             'superseded_at': now}})
        self.db.funnel_board_definitions.update_many(
            {'source': source, 'board_type': {'$in': board_types},
             'run_id': {'$ne': run_id}},
            {'$set': {'active': False, 'superseded_by': run_id,
                      'superseded_at': now}})
        prior = list(self.db.funnel_board_data_runs.find(
            {'as_of_date': as_of_date, '_id': {'$ne': run_id}}, {'_id': 1}))
        prior_ids = [item['_id'] for item in prior]
        if prior_ids:
            self.db.funnel_board_data_runs.update_many(
                {'_id': {'$in': prior_ids}},
                {'$set': {'status': 'superseded', 'superseded_by': run_id,
                          'superseded_at': now}})
        board_count = len({str((row.to_dict() if hasattr(row, 'to_dict') else row)['board_id'])
                           for row in memberships})
        receipt = {
            '_id': run_id, 'source': source, 'as_of_date': as_of_date,
            'observed_at': observed_at, 'status': 'completed',
            'source_quality': source_quality,
            'definition_count': definition_count,
            'membership_count': membership_count,
            'board_count': board_count,
            'revision': len(prior_ids) + 1,
            'supersedes': prior_ids,
            'errors': list(errors or []),
            'created_at': now,
        }
        self.db.funnel_board_data_runs.replace_one({'_id': run_id}, receipt, upsert=True)
        return receipt

    def definitions(self) -> list[dict[str, Any]]:
        return list(self.db.funnel_board_definitions.find(
            {'active': {'$ne': False}}, {'_id': 0}).sort('board_id', 1))

    def memberships(self, as_of_date: str | None = None) -> list[dict[str, Any]]:
        query: dict[str, Any] = {'active': {'$ne': False}}
        if as_of_date:
            query['as_of_date'] = as_of_date
        return list(self.db.funnel_board_memberships.find(
            query, {'_id': 0}).sort([('board_id', 1), ('security_id', 1)]))

    def latest_run(self, as_of_date: str | None = None) -> dict[str, Any] | None:
        query: dict[str, Any] = {'status': 'completed'}
        if as_of_date:
            query['as_of_date'] = as_of_date
        return self.db.funnel_board_data_runs.find_one(
            query, sort=[('created_at', -1)])

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.funnel_board_data_runs.find_one({'_id': run_id})
