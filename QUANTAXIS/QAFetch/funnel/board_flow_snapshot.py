"""Read normalized board fund-flow snapshots from MongoDB.

This module is read-only. It never fetches a source, never selects a source
implicitly and never falls back to member K-line aggregation. A caller must
name the snapshot source and the as-of date explicitly.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')

BOARD_FLOW_COLLECTION = 'board_flow_snapshots'
FACTOR_VERSION = 'board_flow_v1'


class BoardFlowSnapshotError(RuntimeError):
    """Missing, ambiguous or inconsistent board-flow snapshot evidence."""


def board_flow_score(net_inflow_yuan: float) -> float:
    """Source board money score: 50 + clamp(net/1e8*2.5, -25, 25)."""
    value = float(net_inflow_yuan) / 1e8 * 2.5
    value = max(-25.0, min(25.0, value))
    return round(max(0.0, min(100.0, 50.0 + value)), 2)


class BoardFlowSnapshotReader:
    """Explicit, provenance-checked reads of one snapshot source."""

    def __init__(self, database: Any, *, source: str,
                 collection: str = BOARD_FLOW_COLLECTION):
        if database.name != 'quantaxis':
            raise ValueError('board flow snapshots must use the configured quantaxis database')
        if not isinstance(source, str) or not source.strip():
            raise ValueError('an explicit board flow source is required')
        self.database = database
        self.source = source.strip()
        self.collection = collection

    def latest(self, as_of_date: date | str,
               board_names: Iterable[str] | None = None) -> dict[str, dict[str, Any]]:
        day = (as_of_date.isoformat() if isinstance(as_of_date, date)
               else str(as_of_date))
        if not day or len(day) != 10:
            raise BoardFlowSnapshotError(f'invalid as-of date: {as_of_date!r}')
        query: dict[str, Any] = {'source': self.source, 'as_of_date': day,
                                 'active': {'$ne': False}}
        run = self.database['board_flow_runs'].find_one(
            {'source': self.source, 'as_of_date': day, 'status': 'completed'},
            {'_id': 1}, sort=[('created_at', -1)])
        if run is not None:
            query['run_id'] = run['_id']
        names = tuple(sorted(str(name) for name in board_names)) if board_names else ()
        if names:
            query['board_name'] = {'$in': list(names)}
        rows = list(self.database[self.collection].find(query, {'_id': 0}))
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            name = str(row.get('board_name') or '').strip()
            if not name:
                raise BoardFlowSnapshotError('board flow row without board_name')
            if name in result:
                raise BoardFlowSnapshotError(
                    f'ambiguous board flow snapshot for {name!r}; '
                    'multiple rows share the same name')
            result[name] = self._normalize(row)
        observed = {item['observed_at'] for item in result.values()}
        if len(observed) > 1:
            raise BoardFlowSnapshotError(
                'mixed board flow observation times; '
                're-collect every board type for the same as-of date')
        run_ids = {item['run_id'] for item in result.values() if item.get('run_id')}
        if len(run_ids) > 1:
            raise BoardFlowSnapshotError(
                'mixed board flow collection runs; '
                're-collect every board type for the same as-of date')
        return result

    def dates(self) -> list[str]:
        return sorted(self.database[self.collection].distinct(
            'as_of_date', {'source': self.source}))

    def _normalize(self, row: dict[str, Any]) -> dict[str, Any]:
        name = str(row['board_name'])
        if row.get('is_proxy') is not False:
            raise BoardFlowSnapshotError(
                f'{name}: proxy flow is not accepted as real board money')
        if row.get('source_quality') not in ('ok', 'partial'):
            raise BoardFlowSnapshotError(
                f'{name}: source_quality={row.get("source_quality")!r} is not usable')
        net = row.get('real_main_flow')
        if isinstance(net, bool) or not isinstance(net, (int, float)):
            raise BoardFlowSnapshotError(f'{name}: real_main_flow is not numeric')
        ratio = row.get('real_main_flow_ratio')
        if ratio is not None and (isinstance(ratio, bool) or
                                  not isinstance(ratio, (int, float))):
            raise BoardFlowSnapshotError(
                f'{name}: real_main_flow_ratio is not numeric')
        observed_at = row.get('observed_at')
        if not isinstance(observed_at, str) or not observed_at.strip():
            raise BoardFlowSnapshotError(f'{name}: observed_at is required')
        try:
            available = datetime.fromisoformat(observed_at)
        except ValueError as exc:
            raise BoardFlowSnapshotError(
                f'{name}: observed_at is not ISO-8601') from exc
        if available.tzinfo is None:
            raise BoardFlowSnapshotError(f'{name}: observed_at requires a timezone')
        observed_date = available.astimezone(SHANGHAI).date().isoformat()
        if observed_date != str(row.get('as_of_date')):
            raise BoardFlowSnapshotError(
                f'{name}: observed_at date {observed_date} differs from '
                f'as_of_date {row.get("as_of_date")}')
        factor_version = str(row.get('factor_version') or '')
        if factor_version != FACTOR_VERSION:
            raise BoardFlowSnapshotError(
                f'{name}: unsupported factor_version {factor_version!r}')
        score = board_flow_score(float(net))
        stored = row.get('board_flow_score')
        if isinstance(stored, bool) or not isinstance(stored, (int, float)):
            raise BoardFlowSnapshotError(f'{name}: board_flow_score is not numeric')
        if abs(float(stored) - score) > 0.01:
            raise BoardFlowSnapshotError(
                f'{name}: stored board_flow_score {stored} differs from '
                f'recomputed {score}')
        return {
            'board_name': name,
            'board_type': row.get('board_type'),
            'source': self.source,
            'as_of_date': str(row.get('as_of_date')),
            'observed_at': observed_at,
            'available_at': available,
            'factor_version': factor_version,
            'source_quality': row.get('source_quality'),
            'run_id': row.get('run_id'),
            'real_main_flow': float(net),
            'real_main_flow_yi': float(net) / 1e8,
            'real_main_flow_ratio': (float(ratio) if ratio is not None else 0.0),
            'board_flow_score': score,
        }
