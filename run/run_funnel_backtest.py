"""Compute and persist PIT-safe forward returns for funnel buy/watch signals."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_HORIZONS = (1, 3, 5, 10, 20)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', action='append', default=[])
    parser.add_argument('--start', default='')
    parser.add_argument('--end', default='')
    parser.add_argument('--horizons', default=','.join(str(item) for item in DEFAULT_HORIZONS))
    parser.add_argument('--signals', default='buy,watch')
    parser.add_argument('--cost-bps', type=float, default=15.0)
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--min-candidates', type=int, default=1000,
                        help='ignore limited/smoke runs below this candidate count')
    parser.add_argument('--all-runs', action='store_true',
                        help='evaluate every matching run instead of one full run per as-of date')
    parser.add_argument('--allow-unverified', action='store_true',
                        help='disable the strict-PIT gate; results are marked data_mode=forward')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--output', type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from pymongo import MongoClient
    from run._bootstrap import load_database_uri
    from run._funnel_packages import component, load_funnel_packages

    packages = load_funnel_packages(('QAFetch', 'QAStrategy', 'QASU'))
    BACKTEST = component(packages, 'QAStrategy', 'backtest')
    SOURCE = component(packages, 'QAFetch', 'outcomes')
    PIT = component(packages, 'QAFetch', 'pit')
    STORAGE = component(packages, 'QASU', 'backtest_repository')
    PIT_STORAGE = component(packages, 'QASU', 'pit_repository')
    horizons = tuple(int(item) for item in args.horizons.split(',') if item.strip())
    signals = tuple(item.strip() for item in args.signals.split(',') if item.strip())
    if not horizons or not signals:
        raise SystemExit('--horizons and --signals must be nonempty')
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=10000, connectTimeoutMS=10000,
                         socketTimeoutMS=30000, appname='quantaxis-funnel-backtest')
    try:
        database = client.quantaxis
        source = SOURCE.OutcomeSource(database)
        repository = STORAGE.BacktestRepository(database)
        repository.initialize()
        pit_repository = PIT_STORAGE.PitAuditRepository(database)
        pit_repository.initialize()
        auditor = PIT.PitAuditor(database)
        criteria = {'environment': 'dev', 'status': {'$in': ['completed', 'partial']}}
        if args.run_id:
            criteria['run_id'] = {'$in': list(args.run_id)}
        if args.start or args.end:
            window = {}
            if args.start:
                window['$gte'] = args.start
            if args.end:
                window['$lte'] = args.end
            criteria['parameters.as_of_date'] = window
        candidates_runs = list(database.funnel_scan_runs.find(
            criteria, {'_id': 0, 'run_id': 1, 'parameters': 1, 'created_at': 1,
                       'parameter_version': 1, 'result.model_version': 1,
                       'result.candidate_count': 1, 'result.calibration_version': 1},
            max_time_ms=15000).sort('created_at', 1))
        for run in candidates_runs:
            if not (run.get('result') or {}).get('candidate_count'):
                run['result'] = dict(run.get('result') or {}, candidate_count=database
                                     .funnel_scan_candidates.count_documents(
                                         {'run_id': run['run_id'], 'environment': 'dev'}))
        if args.all_runs:
            runs = candidates_runs
        else:
            selected: dict[str, dict] = {}
            for run in candidates_runs:
                count = int((run.get('result') or {}).get('candidate_count') or 0)
                if count < args.min_candidates:
                    continue
                as_of = str((run.get('parameters') or {}).get('as_of_date') or '')
                current = selected.get(as_of)
                if current is None or (count, str(run.get('created_at'))) > (
                        int((current.get('result') or {}).get('candidate_count') or 0),
                        str(current.get('created_at'))):
                    selected[as_of] = run
            runs = sorted(selected.values(), key=lambda item: str(item.get('created_at')))
        runner = BACKTEST.ForwardOutcomeRunner(
            source, horizons=horizons, cost_bps=args.cost_bps, signals=signals,
            pit_audit=auditor.audit_run, require_pit=not args.allow_unverified)
        evaluations = []
        for run in runs:
            candidates = list(database.funnel_scan_candidates.find(
                {'run_id': run['run_id'], 'environment': 'dev',
                 'signal': {'$in': list(signals)}},
                {'_id': 0, 'security_id': 1, 'name': 1, 'signal': 1, 'sector': 1,
                 'details': 1}, max_time_ms=30000))
            evaluations.append((run, candidates))
        trades = []
        skipped = []
        for run, candidates in evaluations:
            if not args.allow_unverified:
                audit = auditor.audit_run(run['run_id'])
                pit_repository.upsert(audit)
                if not audit.get('ready'):
                    skipped.append({'run_id': run['run_id'],
                                    'as_of_date': audit.get('as_of_date'),
                                    'blocking_reasons': audit.get('blocking_reasons')})
                    continue
            trades.extend(runner.evaluate_run(run, candidates))
        summary = dict(BACKTEST.summarize(trades), pit={
            'strict': not args.allow_unverified,
            'skipped': skipped,
        }, scope={
            'run_ids': [run['run_id'] for run in runs],
            'start': args.start or None, 'end': args.end or None,
            'horizons': list(horizons), 'signals': list(signals),
            'cost_bps': args.cost_bps, 'strict_pit': not args.allow_unverified,
        })
        if not args.dry_run:
            repository.upsert_trades(trades)
            summary['refresh_id'] = repository.record_refresh(summary)
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        print(text)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + '\n', encoding='utf-8')
        return 0
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
