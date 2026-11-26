"""Rebuild continuous canonical QFQ series from stored RAW history.

Read-only unless ``--write`` is passed. This is the explicit backfill/admin entry;
the daily collection performs the same idempotent sync automatically.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run._bootstrap import configure_backend


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', choices=('dev', 'prod'), default='dev')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--security', action='append', default=[])
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    configure_backend(args.env, args.database_config)
    from QUANTAXIS.QASU.qfq_canonical import CanonicalQFQRepository
    from QUANTAXIS.QAUtil.QASetting import QASETTING
    database = QASETTING.client.quantaxis
    repository = CanonicalQFQRepository(database, environment=args.env)
    if args.write:
        repository.initialize()
    identities = sorted(set(args.security))
    if args.all:
        cursor = database.stock_list.find(
            {'market': {'$in': ['SH', 'SZ', 'BJ']}},
            {'_id': 0, 'security_id': 1}, max_time_ms=30000).sort([('market', 1), ('code', 1)])
        identities = [row['security_id'] for row in cursor]
    if args.limit is not None:
        if args.limit < 1:
            parser.error('--limit must be positive')
        identities = identities[:args.limit]
    if not identities:
        parser.error('provide --security, --all or --limit with a resolvable universe')
    if not 1 <= args.workers <= 8:
        parser.error('--workers must be 1..8')
    started = datetime.now(timezone.utc)
    succeeded = failed = skipped = 0
    failures = []
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def run_one(security_id):
        return security_id, repository.sync(security_id, run_id='backfill', write=args.write)

    with ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix='qfq-canonical') as pool:
        futures = {pool.submit(run_one, security_id): security_id for security_id in identities}
        for index, future in enumerate(as_completed(futures), 1):
            security_id = futures[future]
            try:
                _, receipt = future.result()
                if receipt['status'] == 'skipped':
                    skipped += 1
                else:
                    succeeded += 1
            except Exception as exc:
                failed += 1
                if len(failures) < 50:
                    failures.append({'security_id': security_id, 'error_type': type(exc).__name__,
                                     'error': str(exc)})
            if index % 100 == 0:
                print(json.dumps({'processed': index, 'total': len(identities),
                                  'succeeded': succeeded, 'skipped': skipped,
                                  'failed': failed}, ensure_ascii=False), flush=True)
    summary = {'status': 'completed' if not failed else 'partial',
               'mode': 'write' if args.write else 'dry_run',
               'environment': args.env, 'total': len(identities),
               'succeeded': succeeded, 'skipped': skipped, 'failed': failed,
               'failures': failures,
               'elapsed_seconds': round((datetime.now(timezone.utc) - started).total_seconds(), 3)}
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
