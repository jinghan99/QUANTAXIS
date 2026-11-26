"""Wait for one trading day's scheduled jobs, verify receipts and rerun the scan.

This is a read-only monitor until all scheduled receipts exist; only after that
does it invoke the normal Mongo scan CLI. It never fabricates a date and never
connects to PostgreSQL.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
import subprocess
import sys
import time as sleep_time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SHANGHAI = ZoneInfo('Asia/Shanghai')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', default='')
    parser.add_argument('--wait', action='store_true',
                        help='wait until 16:55 Asia/Shanghai before checking')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--timeout-hours', type=float, default=5.0)
    parser.add_argument('--poll-seconds', type=int, default=60)
    parser.add_argument('--heartbeat-seconds', type=int, default=1800)
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--no-scan', action='store_true')
    return parser.parse_args()


def _status_path(target: str) -> Path:
    return ROOT / 'samples/funnel' / f'scheduled-verification-{target}.status.json'


def _write_status(target: str, **fields) -> None:
    path = _status_path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(fields, target=target,
                                    updated_at=datetime.now(SHANGHAI).isoformat(),
                                    pid=__import__('os').getpid()),
                               ensure_ascii=False, indent=2), encoding='utf-8')


def _iso(value):
    return value.isoformat() if value else None


def checks(db, target: str) -> tuple[dict, list[str]]:
    report = {'date': target, 'checked_at': datetime.now(SHANGHAI).isoformat()}
    missing = []

    task = db.market_data_tasks.find_one(
        {'parameters.start_date': target, 'parameters.end_date': target,
         'status': {'$in': ['completed', 'partial']},
         'succeeded': {'$gt': 50}},
        sort=[('created_at', -1)])
    report['daily_bar_task'] = ({
        'task_id': task['_id'], 'status': task.get('status'),
        'processed': task.get('processed'), 'succeeded': task.get('succeeded'),
        'failed': task.get('failed'), 'created_at': task.get('created_at'),
    } if task else None)
    if task is None:
        missing.append('daily_bar_task')

    board_run = db.funnel_board_data_runs.find_one(
        {'as_of_date': target, 'status': 'completed'},
        sort=[('created_at', -1)])
    report['board_data_run'] = ({
        'run_id': board_run['_id'], 'definitions': board_run.get('definition_count'),
        'memberships': board_run.get('membership_count'),
        'created_at': board_run.get('created_at'),
    } if board_run else None)
    if board_run is None:
        missing.append('board_data_run')

    flow_run = db.board_flow_runs.find_one(
        {'as_of_date': target, 'status': 'completed'},
        sort=[('created_at', -1)])
    report['board_flow_run'] = ({
        'run_id': flow_run['_id'], 'saved_count': flow_run.get('saved_count'),
        'created_at': flow_run.get('created_at'),
    } if flow_run else None)
    if flow_run is None:
        missing.append('board_flow_run')

    snapshot = db.funnel_bar_snapshots.find_one(
        {'as_of_date': target, 'status': {'$in': ['completed', 'partial']},
         'security_count': {'$gte': 50}},
        sort=[('created_at', -1)])
    report['funnel_bar_snapshot'] = ({
        'snapshot_id': snapshot['_id'], 'status': snapshot.get('status'),
        'security_count': snapshot.get('security_count'),
        'failed_count': snapshot.get('failed_count'),
        'first_date': snapshot.get('first_date'), 'last_date': snapshot.get('last_date'),
        'created_at': snapshot.get('created_at'),
    } if snapshot else None)
    if snapshot is None:
        missing.append('funnel_bar_snapshot')

    benchmark = db.funnel_benchmark_klines.find_one(
        {'benchmark_id': 'tencent:sh_comp', 'bar_time': target}, {'_id': 0})
    report['benchmark'] = ({'bar_time': benchmark.get('bar_time'),
                            'close': benchmark.get('close')}
                           if benchmark else None)
    if benchmark is None:
        missing.append('benchmark')

    financial = db.funnel_financial_runs.find_one({}, sort=[('created_at', -1)])
    financial_ok = False
    if financial and financial.get('created_at'):
        created = datetime.fromisoformat(financial['created_at'])
        cutoff = datetime.combine(date.fromisoformat(target), time(16, 30), SHANGHAI)
        financial_ok = created >= cutoff and int(financial.get('saved_count') or 0) > 0
    report['financial_run'] = ({
        'run_id': financial['_id'], 'saved': financial.get('saved_count'),
        'created_at': financial.get('created_at'),
    } if financial else None)
    if not financial_ok:
        missing.append('financial_run_since_16_30')

    raw_samples = {}
    for security_id in ('SH:600000', 'SZ:000001'):
        market, code = security_id.split(':')
        row = db.stock_day.find_one({'market': market, 'code': code},
                                    {'_id': 0, 'date': 1, 'close': 1},
                                    sort=[('date', -1)])
        raw_samples[security_id] = row
    report['stock_day_samples'] = raw_samples
    if any(not row or row.get('date') != target for row in raw_samples.values()):
        missing.append('stock_day_sample_not_current')

    return report, missing


def run_scan(target: str, snapshot_id: str, database_config: Path | None) -> dict:
    log = Path('/tmp/opencode') / f'scheduled_mongo_scan_{target}.log'
    command = [
        sys.executable, '-B', str(ROOT / 'run/start_funnel_scan.py'),
        '--source', 'mongo', '--as-of', target, '--limit', '6000',
        '--bar-snapshot-id', snapshot_id,
        '--board-flow-mode', 'snapshot', '--board-flow-source', 'sina',
        '--technical-window', '0', '--technical-minimum-bars', '200',
        '--profile-mode', 'computed', '--volume-ratio-mode', 'kline',
        '--fundamental-mode', 'external',
        '--decision-time', f'{target}T23:59:00+08:00',
    ]
    if database_config:
        command.extend(['--database-config', str(database_config)])
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    log.write_text((completed.stdout or '') + (completed.stderr or ''),
                   encoding='utf-8')
    return {'returncode': completed.returncode, 'log': str(log),
            'stdout_tail': (completed.stdout or '')[-2000:]}


def main() -> int:
    args = parse_args()
    target = args.date or datetime.now(SHANGHAI).date().isoformat()
    date.fromisoformat(target)
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=30000, appname='quantaxis-scheduled-verify')
    db = client.quantaxis
    try:
        if args.wait:
            close_time = datetime.combine(date.fromisoformat(target), time(16, 55),
                                          SHANGHAI)
            _write_status(target, state='waiting', wake_at=close_time.isoformat(),
                          message='waiting for 16:55 Asia/Shanghai')
            print(f'[verify] waiting until {close_time.isoformat()}', flush=True)
            heartbeat = max(60, args.heartbeat_seconds)
            while datetime.now(SHANGHAI) < close_time:
                remaining = (close_time - datetime.now(SHANGHAI)).total_seconds()
                sleep_time.sleep(min(float(heartbeat), max(5.0, remaining)))
                if datetime.now(SHANGHAI) < close_time:
                    _write_status(target, state='waiting',
                                  wake_at=close_time.isoformat(),
                                  remaining_seconds=round(remaining))
                    print(f'[verify] heartbeat remaining={remaining:.0f}s',
                          flush=True)
        deadline = datetime.now(SHANGHAI) + timedelta(hours=args.timeout_hours)
        while True:
            report, missing = checks(db, target)
            print(json.dumps({'ready': not missing, 'missing': missing,
                              **report}, ensure_ascii=False, indent=2), flush=True)
            if not missing:
                break
            if args.check_only:
                return 1
            _write_status(target, state='checking', missing=missing,
                          wake_at=None, **{k: report[k] for k in
                                           ('daily_bar_task', 'board_data_run',
                                            'board_flow_run', 'funnel_bar_snapshot',
                                            'benchmark', 'financial_run')})
            if datetime.now(SHANGHAI) >= deadline:
                out = ROOT / 'samples/funnel' / f'scheduled-verification-{target}.json'
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps({'ready': False, 'missing': missing,
                                           **report}, ensure_ascii=False, indent=2),
                               encoding='utf-8')
                _write_status(target, state='timeout', missing=missing)
                print(f'[verify] timeout; missing={missing}; evidence={out}', flush=True)
                return 1
            sleep_time.sleep(max(10, args.poll_seconds))
        result = {'ready': True, **report}
        _write_status(target, state='scanning', missing=[],
                      snapshot_id=report['funnel_bar_snapshot']['snapshot_id'])
        if not args.no_scan:
            result['scan'] = run_scan(target, report['funnel_bar_snapshot']['snapshot_id'],
                                      args.database_config)
        out = ROOT / 'samples/funnel' / f'scheduled-verification-{target}.json'
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding='utf-8')
        _write_status(target, state='ready' if not result.get('scan', {}).get(
            'returncode', 0) else 'scan_failed',
                      scan=result.get('scan'))
        print(f'[verify] ready; evidence={out}', flush=True)
        return 0 if result.get('scan', {}).get('returncode', 0) == 0 else 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
