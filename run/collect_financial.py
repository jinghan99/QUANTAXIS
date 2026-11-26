"""Collect TDX historical financial reports into MongoDB."""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=('tdx',), default='tdx')
    parser.add_argument('--count', type=int, default=8,
                        help='number of recent quarter-end archives')
    parser.add_argument('--report-dates', default='',
                        help='comma-separated YYYY-MM-DD; overrides --count')
    parser.add_argument('--cache-dir', type=Path,
                        default=ROOT / 'samples/financial/tdx')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--no-initialize', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages(('QAFetch', 'QASU'))
    fetch = component(packages, 'QAFetch', 'financial')
    repo_cls = component(packages, 'QASU', 'financial').FinancialRepository
    dates = ([date.fromisoformat(item.strip()) for item in args.report_dates.split(',')
              if item.strip()] or None)
    try:
        reports, files = fetch.collect_financial_reports(
            report_dates=dates, count=args.count, cache_dir=args.cache_dir)
    except Exception as exc:
        print(f'[financial] collection failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    print(f'[financial] source={args.source} files={len(files)} reports={len(reports)} '
          f"dates={sorted({r.report_date for r in reports})}", flush=True)
    for item in files:
        print(f"  {item['name']} bytes={item['downloaded_bytes']} rows={item['rows']}",
              flush=True)
    if args.dry_run:
        print('[financial] dry-run: no database write', flush=True)
        return 0
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=30000, appname='quantaxis-financial')
    try:
        repo = repo_cls(client.quantaxis)
        if not args.no_initialize:
            repo.initialize()
        receipt = repo.save(reports, source=args.source,
                            observed_at=reports[0].observed_at)
        readback = repo.reports('SH:600000', as_of_date=date.today().isoformat(), limit=4)
        print(f"[financial] run_id={receipt['_id']} saved={receipt['saved_count']} "
              f"dates={receipt['report_dates']} readback={len(readback)}", flush=True)
        for row in readback:
            print(f"  {row['security_id']} {row['report_date']} eps={row['eps']} "
                  f"bps={row['bps']} roe={row['roe_pct']} publish={row['publish_date']} "
                  f"source={row['publish_date_source']}", flush=True)
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
