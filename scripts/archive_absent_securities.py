"""Archive collected identities that the current TDX list no longer serves.

The full-scope collection reports skipped identities, but the task document
caps ``unavailable_scope`` at 200 entries. This maintenance command therefore
compares ``stock_list`` against the *current* TDX universe by default, copies
the absent documents into ``stock_list_inactive_archive`` and then removes them
from the active list.

Historical ``stock_day`` / ``stock_xdxr`` / ``stock_day_qfq`` rows are untouched.
Dry run by default; pass ``--apply`` to archive and delete.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def current_tdx_identities():
    from QUANTAXIS.QAFetch.tdx_daily import TdxDailySource

    source = TdxDailySource(lambda *args, **kwargs: None, lambda: False)
    universe, coverage = source.universe()
    return {row['security_id'] for row in universe}, coverage


def latest_task_with_skips(database):
    return database.market_data_tasks.find_one(
        {'unavailable_scope.0': {'$exists': True}},
        {'_id': 1, 'unavailable_scope': 1, 'created_at': 1, 'status': 1},
        sort=[('created_at', -1)], max_time_ms=15000)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=('tdx', 'task'), default='tdx',
                        help='derive absent identities from the live TDX list (default) or a task')
    parser.add_argument('--task-id', default=None,
                        help='task id holding unavailable_scope; default is the latest')
    parser.add_argument('--apply', action='store_true', help='archive and delete; default dry-run')
    args = parser.parse_args()

    from pymongo import MongoClient
    from run._bootstrap import configure_backend

    # QUANTAXIS import-time state needs the configured URI before the import.
    configure_backend('dev')
    task = None
    if args.source == 'tdx':
        try:
            tdx_ids, coverage = current_tdx_identities()
        except Exception as exc:
            raise SystemExit(f'current TDX universe unavailable: {type(exc).__name__}: {exc}') from exc
        print('tdx universe', len(tdx_ids), coverage.get('market_counts'))
    else:
        client = MongoClient(os.environ['MONGODB_URI'], serverSelectionTimeoutMS=10000,
                             socketTimeoutMS=60000)
        try:
            database = client.quantaxis
            task = (database.market_data_tasks.find_one({'_id': args.task_id}, max_time_ms=15000)
                    if args.task_id else latest_task_with_skips(database))
        finally:
            client.close()
        if not task:
            raise SystemExit('no task with unavailable_scope found')
        tdx_ids = None
        print('task', task['_id'], task.get('created_at'), 'status', task.get('status'),
              'recorded', len(task.get('unavailable_scope') or []))

    client = MongoClient(os.environ['MONGODB_URI'], serverSelectionTimeoutMS=10000,
                         socketTimeoutMS=60000)
    try:
        database = client.quantaxis
        stock_rows = list(database.stock_list.find(
            {'market': {'$exists': True}, 'code': {'$exists': True}},
            {'_id': 0, 'market': 1, 'code': 1, 'security_id': 1, 'name': 1},
            max_time_ms=30000))
        stock_ids = {row['security_id'] for row in stock_rows}
        if args.source == 'tdx':
            identities = sorted(stock_ids - tdx_ids)
        else:
            identities = sorted(set(task.get('unavailable_scope') or []) & stock_ids)
        if not identities:
            print('no absent identities; nothing to do')
            return 0
        print('absent identities', len(identities), identities[:8], '...')
        if task is None:
            task = latest_task_with_skips(database)
        evidence_id = task['_id'] if task else None
        print('evidence task', evidence_id)

        documents = list(database.stock_list.find(
            {'security_id': {'$in': identities}}, max_time_ms=30000))
        found = sorted({row['security_id'] for row in documents})
        missing = sorted(set(identities) - set(found))
        print('stock_list matched', len(documents), 'missing', len(missing), missing[:8])
        before = database.stock_list.count_documents({}, maxTimeMS=15000)
        print('stock_list before', before, 'after', before - len(documents))

        if not args.apply:
            print('dry-run; pass --apply to archive and delete')
            return 0

        if documents:
            for row in documents:
                archived = dict(row)
                archived.pop('_id', None)
                archived.update(archived_at=utc_now(),
                                archive_reason='absent_from_current_tdx_list',
                                archive_task_id=evidence_id)
                database.stock_list_inactive_archive.update_one(
                    {'market': row['market'], 'code': row['code']},
                    {'$setOnInsert': archived}, upsert=True)
            result = database.stock_list.delete_many({'security_id': {'$in': found}})
            print('archived', len(documents), 'deleted', result.deleted_count)
        after = database.stock_list.count_documents({}, maxTimeMS=15000)
        archive = database.stock_list_inactive_archive.count_documents({}, maxTimeMS=15000)
        print('verify stock_list', after, 'archive', archive)
        if after != before - len(documents):
            raise SystemExit('stock_list count readback mismatch')
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
