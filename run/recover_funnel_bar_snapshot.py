"""Recover a funnel bar snapshot whose receipt write failed after bars were saved.

This is an explicit operations tool. It never invents bars: it only publishes a
partial snapshot receipt for a task whose succeeded securities and terminal bars
already exist in ``funnel_bars``.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from pymongo import MongoClient
    from run._bootstrap import load_database_uri

    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=10000, connectTimeoutMS=10000,
                         socketTimeoutMS=30000, appname='quantaxis-funnel-snapshot-recover')
    try:
        database = client.quantaxis
        task = database.funnel_bar_tasks.find_one({'_id': args.task_id})
        if task is None:
            raise SystemExit('task not found')
        if task.get('status') not in ('failed', 'partial'):
            raise SystemExit(f"task status {task.get('status')} is not failed/partial")
        succeeded = int(task.get('succeeded') or 0)
        failed = int(task.get('failed') or 0)
        if succeeded < 50:
            raise SystemExit('task has too few succeeded securities')
        params = task.get('parameters') or {}
        end_date = str(params.get('end_date') or '')[:10]
        if not end_date:
            raise SystemExit('task has no end_date')
        first = database.funnel_bars.find_one(
            {'snapshot_id': args.task_id, 'adjustment': 'qfq'},
            {'_id': 0, 'date': 1}, sort=[('date', 1)], max_time_ms=15000)
        last = database.funnel_bars.find_one(
            {'snapshot_id': args.task_id, 'adjustment': 'qfq'},
            {'_id': 0, 'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        terminal = database.funnel_bars.find_one(
            {'snapshot_id': args.task_id, 'adjustment': 'qfq', 'date': end_date},
            {'_id': 0, 'security_id': 1}, max_time_ms=15000)
        if not first or not last or not terminal:
            raise SystemExit('no terminal bars for the task snapshot; rerun collection instead')
        now = datetime.now(timezone.utc).isoformat()
        snapshot = {
            '_id': args.task_id, 'as_of_date': end_date,
            'start_date': params.get('start_date'), 'end_date': end_date,
            'first_date': first['date'], 'last_date': last['date'],
            'security_count': succeeded, 'failed_count': failed,
            'source': task.get('source') or 'TDX', 'environment': 'dev',
            'status': 'partial', 'created_at': now,
            'algorithm': 'QUANTAXIS._QA_data_stock_to_fq:qfq:recovered',
            'recovered_from_task': args.task_id,
            'recovery_reason': 'snapshot receipt write failed after bars were saved; '
                               'bars are preserved and marked partial',
        }
        result = {'task_id': args.task_id, 'snapshot': snapshot,
                  'task_update': {'status': 'partial', 'phase': 'finished',
                                  'snapshot_id': args.task_id, 'finished_at': now,
                                  'validation_status': 'partial'}}
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if args.dry_run:
            return 0
        database.funnel_bar_snapshots.replace_one(
            {'_id': args.task_id}, snapshot, upsert=True)
        database.funnel_bar_tasks.update_one(
            {'_id': args.task_id},
            {'$set': {'status': 'partial', 'phase': 'finished',
                      'snapshot_id': args.task_id, 'finished_at': now,
                      'updated_at': now, 'validation_status': 'partial',
                      'recovered_at': now,
                      'recovery_reason': snapshot['recovery_reason']}})
        readback = database.funnel_bar_snapshots.find_one(
            {'_id': args.task_id}, {'_id': 0})
        print(json.dumps({'readback': readback}, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
