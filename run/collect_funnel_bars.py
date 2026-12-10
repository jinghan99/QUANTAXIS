"""Collect a bounded RAW/QFQ funnel bar snapshot into MongoDB.

This entry uses the formal TDX source and the existing QFQ calculation, but
writes only the isolated ``funnel_bars`` / ``funnel_bar_snapshots`` collections.
It never rewrites shared ``stock_day`` / ``stock_day_qfq``.
"""
from __future__ import annotations

import argparse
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
                        help='comma-separated; empty=current TDX universe')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--evidence-root', type=Path,
                        default=ROOT / 'samples/funnel/collection')
    parser.add_argument('--poll-seconds', type=float, default=10.0)
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--record-successes', action='store_true',
                        help='write gzip evidence for every successful source response')
    parser.add_argument('--timeout-seconds', type=int, default=0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    # 必须在导入 QUANTAXIS 业务模块之前应用受校验的配置：QASetting 在无
    # MONGODB_URI 时会读取本地 config.ini（可能指向 localhost），导入即连接并报错。
    from run._bootstrap import configure_backend, load_database_uri
    configure_backend('dev', args.database_config)
    from pymongo import MongoClient
    from QUANTAXIS.QASU.funnel.bar_collection import (
        FunnelBarManager, FunnelBarRepository)
    securities = [item.strip() for item in args.securities.split(',') if item.strip()]
    if not securities:
        from QUANTAXIS.QAFetch.tdx_daily import TdxDailySource
        source = TdxDailySource(lambda *args, **kwargs: None, lambda: False)
        universe, coverage = source.universe()
        securities = [item['security_id'] for item in universe]
        print(f'[funnel-bars] universe=TDX securities={len(securities)} '
              f"counts={coverage.get('market_counts')}", flush=True)
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=30000, appname='quantaxis-funnel-bars')
    manager = None
    task_id = None
    try:
        repo = FunnelBarRepository(client.quantaxis)
        repo.initialize()
        manager = FunnelBarManager(repo, args.evidence_root, 'dev',
                                   workers=args.workers,
                                   record_successes=args.record_successes)
        task = manager.submit({'start_date': args.start_date,
                               'end_date': args.end_date,
                               'securities': securities})
        task_id = task['task_id']
        print(f"[funnel-bars] queued task={task_id} window={args.start_date}..{args.end_date} "
              f'securities={len(securities)}', flush=True)
        started = time.monotonic()
        while True:
            current = repo.task(task_id)
            print(f"[funnel-bars] status={current.get('status')} "
                  f"phase={current.get('phase')} "
                  f"processed={current.get('processed')}/{current.get('total')} "
                  f"succeeded={current.get('succeeded')} failed={current.get('failed')}",
                  flush=True)
            if current.get('status') in ('completed', 'partial', 'failed',
                                         'cancelled', 'interrupted'):
                snapshot = client.quantaxis.funnel_bar_snapshots.find_one(
                    {'_id': task_id})
                print(f"[funnel-bars] finished status={current.get('status')} "
                      f"succeeded={current.get('succeeded')} failed={current.get('failed')} "
                      f"snapshot={snapshot}", flush=True)
                return 0 if current.get('status') in ('completed', 'partial') else 1
            if args.timeout_seconds and time.monotonic() - started > args.timeout_seconds:
                manager.repository.cancel(task_id)
                print('[funnel-bars] timeout; cancellation requested', flush=True)
                return 1
            time.sleep(max(1.0, args.poll_seconds))
    except KeyboardInterrupt:
        if manager is not None and task_id:
            manager.repository.cancel(task_id)
        print('[funnel-bars] interrupted; cancellation requested', flush=True)
        return 130
    finally:
        if manager is not None:
            manager.close()
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
