"""Read-only stock market view: snapshot-bound bars, quote summary and timeline."""
from __future__ import annotations

from datetime import date
from typing import Any

from pymongo import ASCENDING, DESCENDING


class StockViewUnavailable(ValueError):
    pass


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date,)):
        return value.isoformat()
    return str(value)


def resolve_run(db: Any, run_id: str | None = None) -> dict[str, Any]:
    if run_id:
        run = db.funnel_scan_runs.find_one({'_id': run_id, 'environment': 'dev'}, {'_id': 0},
                                            max_time_ms=15000)
    else:
        run = db.funnel_scan_runs.find_one({'environment': 'dev'}, {'_id': 0},
                                            sort=[('created_at', -1)], max_time_ms=15000)
    if not run:
        raise StockViewUnavailable('漏斗运行不存在')
    return run


def snapshot_id_for_run(db: Any, run: dict[str, Any]) -> str:
    for component in (run.get('preflight') or {}).get('components', []):
        if component.get('component') == 'funnel_bar_snapshot' and component.get('snapshot_id'):
            return str(component['snapshot_id'])
    snapshot = db.funnel_bar_snapshots.find_one(
        {'as_of_date': run.get('parameters', {}).get('as_of_date'),
         'status': {'$in': ['completed', 'partial']}},
        {'_id': 1}, sort=[('created_at', -1)], max_time_ms=15000)
    if not snapshot:
        raise StockViewUnavailable('该运行没有可用的行情快照（snapshot）')
    return str(snapshot['_id'])


def _bar_rows(db: Any, snapshot_id: str, security_id: str, adjustment: str,
              as_of_date: str, limit: int) -> list[dict[str, Any]]:
    cursor = db.funnel_bars.find(
        {'snapshot_id': snapshot_id, 'security_id': security_id,
         'adjustment': adjustment, 'date': {'$lte': as_of_date}},
        {'_id': 0, 'date': 1, 'open': 1, 'high': 1, 'low': 1, 'close': 1,
         'vol': 1, 'amount': 1, 'adj': 1, 'anchor': 1, 'algorithm': 1},
        max_time_ms=30000).sort('date', DESCENDING).limit(max(1, min(limit, 600)))
    rows = list(cursor)
    rows.reverse()
    result = []
    for row in rows:
        result.append({
            'date': _iso(row.get('date')), 'open': float(row['open']),
            'high': float(row['high']), 'low': float(row['low']),
            'close': float(row['close']), 'volume': float(row.get('vol') or 0),
            'amount': float(row.get('amount') or 0),
            'adj': row.get('adj'), 'anchor': _iso(row.get('anchor')),
            'algorithm': row.get('algorithm'),
        })
    return result


def stock_bars(db: Any, security_id: str, *, run_id: str | None = None,
               adjustment: str = 'qfq', limit: int = 300) -> dict[str, Any]:
    run = resolve_run(db, run_id)
    snapshot_id = snapshot_id_for_run(db, run)
    as_of = str(run['parameters']['as_of_date'])
    rows = _bar_rows(db, snapshot_id, security_id, adjustment, as_of, limit)
    snapshot = db.funnel_bar_snapshots.find_one({'_id': snapshot_id}, {'_id': 0},
                                                max_time_ms=15000) or {}
    if not rows:
        raise StockViewUnavailable(f'no {adjustment} bars for {security_id}')
    return {
        'security_id': security_id, 'run_id': run.get('run_id'), 'snapshot_id': snapshot_id,
        'as_of_date': as_of, 'adjustment': adjustment, 'bars': rows,
        'first_date': rows[0]['date'], 'last_date': rows[-1]['date'],
        'bar_count': len(rows), 'complete': len(rows) >= 200,
        'anchor': rows[-1].get('anchor'), 'algorithm': rows[-1].get('algorithm'),
        'units': {'price': 'CNY', 'volume': '100-share lots', 'amount': 'CNY'},
        'snapshot_status': snapshot.get('status'),
        'snapshot_security_count': snapshot.get('security_count'),
        'snapshot_failed_count': snapshot.get('failed_count'),
        'warnings': [] if len(rows) >= 200 else ['bars_below_200'],
    }


def stock_summary(db: Any, security_id: str, *, run_id: str | None = None) -> dict[str, Any]:
    run = resolve_run(db, run_id)
    as_of = str(run['parameters']['as_of_date'])
    candidate = db.funnel_scan_candidates.find_one(
        {'run_id': run['run_id'], 'security_id': security_id}, {'_id': 0},
        max_time_ms=15000)
    stock = db.stock_list.find_one(
        {'security_id': security_id}, {'_id': 0, 'code': 1, 'name': 1, 'market': 1},
        max_time_ms=15000)
    if stock is None:
        market, code = security_id.split(':')
        stock = db.stock_list.find_one(
            {'market': market, 'code': code}, {'_id': 0, 'code': 1, 'name': 1, 'market': 1},
            max_time_ms=15000)
    if stock is None and candidate:
        stock = {'code': security_id.split(':')[-1], 'name': candidate.get('name')}
    snapshot_id = snapshot_id_for_run(db, run)
    raw = _bar_rows(db, snapshot_id, security_id, 'raw', as_of, 2)
    qfq = _bar_rows(db, snapshot_id, security_id, 'qfq', as_of, 2)
    if not raw:
        raise StockViewUnavailable(f'no raw quote for {security_id}')
    latest = raw[-1]
    previous = raw[-2] if len(raw) > 1 else None
    pct_change = None
    if previous and previous['close']:
        pct_change = round((latest['close'] / previous['close'] - 1) * 100, 4)
    return {
        'security_id': security_id, 'run_id': run.get('run_id'), 'snapshot_id': snapshot_id,
        'as_of_date': as_of, 'target_date': run.get('parameters', {}).get('target_date'),
        'name': (stock or {}).get('name') or (candidate or {}).get('name') or security_id,
        'code': (stock or {}).get('code') or security_id.split(':')[-1],
        'quote': {
            'raw_close': latest['close'], 'pct_change': pct_change,
            'amount_yi': round(latest['amount'] / 1e8, 4),
            'observed_date': latest['date'], 'source': 'TDX/funnel_bars',
            'qfq_close': qfq[-1]['close'] if qfq else None,
        },
        'candidate': candidate,
        'strategy': {
            'signal': (candidate or {}).get('signal'),
            'scores': (candidate or {}).get('scores'),
            'reasons': (candidate or {}).get('reasons'),
            'model_version': ((candidate or {}).get('details') or {}).get('model_version'),
            'calibration_version': ((candidate or {}).get('details') or {}).get('calibration_version'),
            'parameter_version': run.get('parameter_version'),
            'parameter_hash': run.get('parameter_hash'),
        } if candidate else None,
        'quality': {
            'bar_count': len(qfq), 'complete': len(qfq) >= 200,
            'first_date': qfq[0]['date'] if qfq else None,
            'last_date': qfq[-1]['date'] if qfq else None,
        },
    }


def stock_timeline(db: Any, security_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
    candidates = list(db.funnel_scan_candidates.find(
        {'security_id': security_id, 'signal': {'$in': ['buy', 'watch']}},
        {'_id': 0, 'run_id': 1, 'security_id': 1, 'name': 1, 'sector': 1, 'signal': 1,
         'status': 1, 'scores': 1, 'details.raw_close': 1, 'details.pct_change': 1,
         'details.model_version': 1, 'details.adjusted_price_plan': 1, 'reasons': 1},
        max_time_ms=30000))
    run_ids = sorted({row['run_id'] for row in candidates})
    runs = {row['_id']: row for row in db.funnel_scan_runs.find(
        {'_id': {'$in': run_ids}, 'environment': 'dev'},
        {'run_id': 1, 'status': 1, 'parameters': 1, 'parameter_version': 1,
         'parameter_hash': 1, 'created_at': 1, 'finished_at': 1}, max_time_ms=30000)}
    items = []
    for row in candidates:
        run = runs.get(row['run_id'])
        if not run:
            continue
        details = row.get('details') or {}
        items.append({
            'run_id': row['run_id'], 'as_of_date': run.get('parameters', {}).get('as_of_date'),
            'target_date': run.get('parameters', {}).get('target_date'),
            'created_at': run.get('created_at'), 'run_status': run.get('status'),
            'security_id': row['security_id'], 'name': row.get('name'), 'sector': row.get('sector'),
            'signal': row.get('signal'), 'status': row.get('status'), 'scores': row.get('scores'),
            'raw_close': details.get('raw_close'), 'pct_change': details.get('pct_change'),
            'model_version': details.get('model_version'),
            'parameter_version': run.get('parameter_version'),
            'parameter_hash': run.get('parameter_hash'),
            'reasons': row.get('reasons'), 'adjusted_price_plan': details.get('adjusted_price_plan'),
        })
    items.sort(key=lambda row: (str(row.get('as_of_date') or ''), str(row.get('created_at') or '')))
    return items[-max(1, min(limit, 100)):]


def stock_snapshot(db: Any, security_id: str, run_id: str) -> dict[str, Any]:
    run = resolve_run(db, run_id)
    candidate = db.funnel_scan_candidates.find_one(
        {'run_id': run_id, 'security_id': security_id}, {'_id': 0}, max_time_ms=15000)
    if not candidate:
        raise StockViewUnavailable('candidate not found for this run')
    return {'run': run, 'candidate': candidate}
