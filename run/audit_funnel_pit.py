"""Audit strict point-in-time readiness for funnel runs and as-of dates."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', action='append', default=[])
    parser.add_argument('--as-of', default='')
    parser.add_argument('--recent-days', type=int, default=60)
    parser.add_argument('--all-runs', action='store_true')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--no-save', action='store_true')
    parser.add_argument('--output', type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from pymongo import MongoClient
    from run._bootstrap import load_database_uri
    from run._funnel_packages import component, load_funnel_packages

    packages = load_funnel_packages(('QAFetch', 'QASU'))
    PIT = component(packages, 'QAFetch', 'pit')
    STORAGE = component(packages, 'QASU', 'pit_repository')
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=10000, connectTimeoutMS=10000,
                         socketTimeoutMS=30000, appname='quantaxis-funnel-pit-audit')
    try:
        database = client.quantaxis
        auditor = PIT.PitAuditor(database)
        repository = STORAGE.PitAuditRepository(database)
        repository.initialize()
        if args.run_id:
            audits = [auditor.audit_run(run_id) for run_id in args.run_id]
        elif args.as_of:
            audits = [auditor.audit(args.as_of)]
        else:
            since = (datetime.now(timezone.utc) - timedelta(days=args.recent_days)).isoformat()
            criteria = {'environment': 'dev', 'status': {'$in': ['completed', 'partial']},
                        'created_at': {'$gte': since} if not args.all_runs else {'$exists': True}}
            run_ids = [row['run_id'] for row in database.funnel_scan_runs.find(
                criteria, {'_id': 0, 'run_id': 1}, max_time_ms=15000)]
            audits = [auditor.audit_run(run_id) for run_id in run_ids]
        if not args.no_save:
            for audit in audits:
                repository.upsert(audit)
        text = json.dumps(audits, ensure_ascii=False, indent=2)
        print(text)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + '\n', encoding='utf-8')
        return 0
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
