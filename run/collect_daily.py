"""Submit and monitor one bounded daily-bar collection task.

This is an entry adapter only: validation, fetching, idempotent writes and
receipts stay in ``QUANTAXIS.QASU.daily_collection``. It does not start the web
service, register a schedule or modify shared collection schemas.
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-date', required=True)
    parser.add_argument('--end-date', required=True)
    parser.add_argument('--securities', default='',
                        help='comma-separated SH:600000,SZ:000001; empty=use --universe')
    parser.add_argument('--universe', choices=('tdx', 'stock_list'), default='tdx',
                        help='explicit security universe when --securities is empty')
    parser.add_argument('--mode', choices=('incremental', 'full'), default='incremental',
                        help='incremental=insert missing only; full=overwrite the window')
    parser.add_argument('--period', choices=('day', 'week', '60min', '30min', '15min', '5min', '1min'),
                        default='day')
    parser.add_argument('--source-mode', choices=('tdx_protocol', 'tdx_archive'),
                        default='tdx_protocol')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--evidence-root', type=Path,
                        default=ROOT / 'samples/collection')
    parser.add_argument('--poll-seconds', type=float, default=10.0)
    parser.add_argument('--timeout-seconds', type=int, default=0,
                        help='0=wait until terminal status')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    from QUANTAXIS.QASU.collection_repository import CollectionRepository
    from QUANTAXIS.QASU.daily_collection import DailyCollectionManager

    securities = [item.strip() for item in args.securities.split(',') if item.strip()]
    if not securities and args.universe == 'tdx':
        from QUANTAXIS.QAFetch.tdx_daily import TdxDailySource
        source = TdxDailySource(lambda *args, **kwargs: None, lambda: False)
        try:
            universe, coverage = source.universe()
        except Exception as exc:
            print(f'[daily] TDX universe unavailable: {type(exc).__name__}: {exc}', flush=True)
            return 1
        securities = [item['security_id'] for item in universe]
        print(f'[daily] universe=TDX securities={len(securities)} '
              f"counts={coverage.get('market_counts')} "
              f"calendar={coverage.get('calendar_coverage')}", flush=True)
    if not securities and args.universe == 'stock_list':
        from run._bootstrap import load_database_uri
        from pymongo import MongoClient
        client = MongoClient(load_database_uri(args.database_config),
                             serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                             socketTimeoutMS=10000, appname='quantaxis-universe-read')
        try:
            securities = sorted(f"{row['market']}:{row['code']}" for row in
                                client.quantaxis.stock_list.find(
                                    {'market': {'$exists': True}, 'code': {'$exists': True}},
                                    {'market': 1, 'code': 1}, max_time_ms=15000)
                                if row.get('market') and row.get('code'))
        finally:
            client.close()
        print(f'[daily] universe=stock_list securities={len(securities)}', flush=True)
    if not securities:
        print('[daily] no securities resolved; refusing an unbounded task', flush=True)
        return 1
    payload = {
        'start_date': args.start_date,
        'end_date': args.end_date,
        'mode': args.mode,
        'period': args.period,
        'source_mode': args.source_mode,
    }
    if securities:
        payload['securities'] = securities
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=20000, appname='quantaxis-daily-collection-cli')
    manager = None
    try:
        repository = CollectionRepository(client.quantaxis)
        repository.initialize()
        manager = DailyCollectionManager(repository, args.evidence_root, 'dev')
        task = manager.submit(payload)
        task_id = task['task_id']
        print(f"[bars] queued task={task_id} period={args.period} "
              f"window={args.start_date}..{args.end_date} mode={args.mode} "
              f"securities={len(securities) or 'full'}", flush=True)
        started = time.monotonic()
        while True:
            current = repository.task(task_id)
            if current is None:
                print('[daily] task disappeared', flush=True)
                return 1
            print(f"[daily] status={current.get('status')} phase={current.get('phase')} "
                  f"processed={current.get('processed')}/{current.get('total')} "
                  f"succeeded={current.get('succeeded')} failed={current.get('failed')}",
                  flush=True)
            if current.get('status') in ('completed', 'partial', 'failed', 'cancelled',
                                         'unsupported', 'interrupted'):
                print(f"[daily] finished status={current.get('status')} "
                      f"processed={current.get('processed')} succeeded={current.get('succeeded')} "
                      f"failed={current.get('failed')} evidence={current.get('evidence_directory')}",
                      flush=True)
                if current.get('status') in ('failed', 'unsupported', 'interrupted'):
                    return 1
                return 0
            if args.timeout_seconds and time.monotonic() - started > args.timeout_seconds:
                print('[daily] timeout; requesting cancellation', flush=True)
                manager.cancel(task_id)
                return 1
            time.sleep(max(0.5, args.poll_seconds))
    except KeyboardInterrupt:
        if manager is not None:
            try:
                manager.cancel(task_id)
            except Exception:
                pass
        print('[daily] interrupted; cancellation requested', flush=True)
        return 130
    finally:
        if manager is not None:
            manager.close()
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
