"""Read-only MongoDB funnel data readiness report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default='')
    parser.add_argument('--database-config', type=Path)
    args = parser.parse_args()
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=20000, appname='quantaxis-funnel-check')
    db = client.quantaxis
    query = {'status': {'$in': ['completed', 'partial']}}
    if args.as_of:
        query['as_of_date'] = args.as_of
    snapshot = db.funnel_bar_snapshots.find_one(
        query, sort=[('created_at', -1)])
    report = {'mongo': db.name, 'as_of': args.as_of or None,
              'bar_snapshot': snapshot}
    if snapshot:
        snapshot_id = snapshot['_id']
        report['bar_counts'] = {
            'raw': db.funnel_bars.count_documents(
                {'snapshot_id': snapshot_id, 'adjustment': 'raw'}, maxTimeMS=30000),
            'qfq': db.funnel_bars.count_documents(
                {'snapshot_id': snapshot_id, 'adjustment': 'qfq'}, maxTimeMS=30000)}
        report['last_bars'] = {
            'raw': db.funnel_bars.find_one(
                {'snapshot_id': snapshot_id, 'adjustment': 'raw'},
                {'_id': 0, 'date': 1}, sort=[('date', -1)])['date'],
            'qfq': db.funnel_bars.find_one(
                {'snapshot_id': snapshot_id, 'adjustment': 'qfq'},
                {'_id': 0, 'date': 1}, sort=[('date', -1)])['date'],
        }
    membership = db.funnel_board_memberships.find_one(
        {'active': {'$ne': False}}, sort=[('as_of_date', -1)])
    report['board_membership'] = {
        'as_of_date': membership['as_of_date'] if membership else None,
        'count': db.funnel_board_memberships.count_documents(
            {'as_of_date': membership['as_of_date'], 'active': {'$ne': False}},
            maxTimeMS=15000) if membership else 0,
        'definitions': db.funnel_board_definitions.count_documents(
            {'active': {'$ne': False}}, maxTimeMS=15000),
    }
    benchmark = db.funnel_benchmark_klines.find_one(
        {'benchmark_id': 'tencent:sh_comp'}, {'_id': 0, 'bar_time': 1, 'close': 1},
        sort=[('bar_time', -1)])
    report['benchmark'] = benchmark
    financial = db.funnel_financial_reports.find_one(
        {'security_id': 'SH:600000'},
        {'_id': 0, 'report_date': 1, 'publish_date_estimate': 1},
        sort=[('report_date', -1)])
    report['financial_sample'] = financial
    report['financial_count'] = db.funnel_financial_reports.count_documents(
        {}, maxTimeMS=15000)
    flow_run = db.board_flow_runs.find_one(
        {'status': 'completed'}, sort=[('created_at', -1)])
    report['board_flow_run'] = {
        'run_id': flow_run['_id'] if flow_run else None,
        'as_of_date': flow_run['as_of_date'] if flow_run else None,
        'saved_count': flow_run.get('saved_count') if flow_run else None,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    client.close()
    ready = bool(snapshot and int(snapshot.get('security_count') or 0) >= 50
                 and report.get('bar_counts', {}).get('qfq')
                 and membership and benchmark and financial)
    return 0 if ready else 1


if __name__ == '__main__':
    raise SystemExit(main())
