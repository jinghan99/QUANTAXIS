"""Persist explicitly collected board fund-flow snapshots in MongoDB.

The repository never drops collections, never touches stock_day/qfq and never
runs a source request. It stores raw rows, normalized flow rows and a run receipt
so a collection can be audited and read back.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any, Iterable
from uuid import uuid4
from zoneinfo import ZoneInfo

from pymongo import ASCENDING


class BoardFlowRepository:
    def __init__(self, database: Any):
        if database.name != 'quantaxis':
            raise ValueError('board flow snapshots must use the configured quantaxis database')
        self.db = database

    def initialize(self) -> None:
        self.db.board_source_snapshots.create_index(
            [('source', ASCENDING), ('as_of_date', ASCENDING), ('board_type', ASCENDING),
             ('board_name', ASCENDING), ('dataset', ASCENDING)], unique=True)
        self.db.board_flow_snapshots.create_index(
            [('source', ASCENDING), ('as_of_date', ASCENDING), ('board_type', ASCENDING),
             ('board_name', ASCENDING), ('flow_source_type', ASCENDING),
             ('factor_version', ASCENDING)], unique=True)
        self.db.board_flow_runs.create_index([('created_at', ASCENDING)])

    @staticmethod
    def _as_of(observed_at: str) -> str:
        return (datetime.fromisoformat(observed_at).astimezone(ZoneInfo('Asia/Shanghai'))
                .date().isoformat())

    @staticmethod
    def _score(net: float | None) -> float:
        if net is None or not isfinite(float(net)):
            raise ValueError('real_main_flow must be a finite number')
        return round(max(0.0, min(100.0, 50.0 + max(-25.0, min(25.0, net / 1e8 * 2.5)))), 2)

    def save(self, rows: Iterable[Any], *, source: str, observed_at: str,
             source_quality: str = 'ok', run_id: str | None = None) -> dict[str, Any]:
        rows = list(rows)
        if not rows:
            raise ValueError('no board flow rows to save')
        as_of = self._as_of(observed_at)
        run_id = run_id or f'bf_{uuid4().hex}'
        now = datetime.now(timezone.utc).isoformat()
        items: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}
        for row in rows:
            item = row.to_dict() if hasattr(row, 'to_dict') else dict(row)
            board_name = str(item['board_name'])
            board_type = str(item['board_type'])
            flow_source_type = str(item.get('flow_source_type') or
                                   ('sina_board_money_flow' if source == 'sina'
                                    else 'eastmoney_sector_fund_flow'))
            key = (source, as_of, board_type, board_name, flow_source_type,
                   'board_flow_v1')
            items[key] = item
        names: dict[str, str] = {}
        for key, item in items.items():
            name, board_type = key[3], key[2]
            if name in names and names[name] != board_type:
                raise ValueError(
                    f'ambiguous board name {name!r} appears as both '
                    f'{names[name]!r} and {board_type!r}')
            names[name] = board_type
            net = item.get('main_net_inflow')
            if (isinstance(net, bool) or not isinstance(net, (int, float))
                    or not isfinite(float(net))):
                raise ValueError(f'{name}: real_main_flow is required')
        board_types = sorted({key[2] for key in items})
        for key, item in items.items():
            _, _, board_type, board_name, flow_source_type, factor_version = key
            net = item.get('main_net_inflow')
            ratio = item.get('main_net_inflow_ratio_pct')
            raw = {
                **item, 'run_id': run_id, 'dataset': 'fund_flow',
                'as_of_date': as_of, 'active': True,
                'source_quality': source_quality,
                'trade_date': item.get('trade_date'),
                'trade_date_source': item.get('trade_date_source', 'not_reported'),
                'updated_at': now,
            }
            self.db.board_source_snapshots.update_one(
                {'source': source, 'as_of_date': as_of, 'board_type': board_type,
                 'board_name': board_name, 'dataset': 'fund_flow'},
                {'$set': raw}, upsert=True)
            normalized = {
                'source': source, 'as_of_date': as_of,
                'board_type': board_type, 'board_name': board_name,
                'flow_source_type': flow_source_type,
                'factor_version': factor_version,
                'board_code': item.get('board_code', ''),
                'pct_change': item.get('pct_change'),
                'amount': item.get('amount'),
                'real_main_flow': net,
                'real_main_flow_ratio': ratio,
                'board_flow_score': self._score(net),
                'is_proxy': False,
                'source_quality': source_quality,
                'coverage_ratio': 1.0 if net is not None else 0.0,
                'provider': item.get('provider'),
                'observed_at': observed_at,
                'trade_date': item.get('trade_date'),
                'trade_date_source': item.get('trade_date_source', 'not_reported'),
                'run_id': run_id, 'active': True, 'updated_at': now,
            }
            self.db.board_flow_snapshots.update_one(
                {'source': source, 'as_of_date': as_of, 'board_type': board_type,
                 'board_name': board_name, 'flow_source_type': flow_source_type,
                 'factor_version': factor_version},
                {'$set': normalized}, upsert=True)
        # A run is a complete snapshot for its board types. Rows that were in an
        # older run but are absent from this one must not be read as current.
        stale = {'source': source, 'as_of_date': as_of,
                 'board_type': {'$in': board_types}, 'run_id': {'$ne': run_id}}
        self.db.board_flow_snapshots.update_many(
            stale, {'$set': {'active': False, 'superseded_by': run_id,
                             'superseded_at': now}})
        self.db.board_source_snapshots.update_many(
            {**stale, 'dataset': 'fund_flow'},
            {'$set': {'active': False, 'superseded_by': run_id,
                      'superseded_at': now}})
        saved = len(items)
        prior = list(self.db.board_flow_runs.find(
            {'source': source, 'as_of_date': as_of, '_id': {'$ne': run_id}}, {'_id': 1}))
        prior_ids = [item['_id'] for item in prior]
        if prior_ids:
            self.db.board_flow_runs.update_many(
                {'_id': {'$in': prior_ids}},
                {'$set': {'status': 'superseded', 'superseded_by': run_id,
                          'superseded_at': now}})
        receipt = {
            '_id': run_id, 'source': source, 'as_of_date': as_of,
            'observed_at': observed_at, 'status': 'completed',
            'source_quality': source_quality, 'raw_row_count': len(rows),
            'saved_count': saved, 'revision': len(prior_ids) + 1,
            'supersedes': prior_ids,
            'created_at': now,
        }
        self.db.board_flow_runs.replace_one({'_id': run_id}, receipt, upsert=True)
        return receipt

    def latest(self, *, as_of_date: str | None = None,
               source: str | None = None) -> list[dict[str, Any]]:
        query: dict[str, Any] = {'active': {'$ne': False}}
        if as_of_date:
            query['as_of_date'] = as_of_date
        if source:
            query['source'] = source
        if as_of_date and source:
            run = self.db.board_flow_runs.find_one(
                {'source': source, 'as_of_date': as_of_date, 'status': 'completed'},
                {'_id': 1}, sort=[('created_at', -1)])
            if run is not None:
                query['run_id'] = run['_id']
        return list(self.db.board_flow_snapshots.find(query, {'_id': 0})
                    .sort([('board_flow_score', -1), ('board_name', 1)]))

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self.db.board_flow_runs.find_one({'_id': run_id}, {'_id': 0})
