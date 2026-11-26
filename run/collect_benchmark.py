"""Collect a Tencent daily benchmark series into MongoDB."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--benchmark', default='tencent:sh_comp')
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--limit', type=int, default=640)
    parser.add_argument('--proxy', default='')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--no-initialize', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages(('QAFetch', 'QASU'))
    fetch = component(packages, 'QAFetch', 'benchmark')
    repo_cls = component(packages, 'QASU', 'benchmark').BenchmarkRepository
    try:
        bars = fetch.collect_benchmark(
            args.benchmark, start=args.start, end=args.end, limit=args.limit,
            proxy=args.proxy or None)
    except Exception as exc:
        print(f'[benchmark] collection failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    print(f'[benchmark] benchmark={args.benchmark} rows={len(bars)} '
          f"range={bars[0].bar_time}..{bars[-1].bar_time} "
          f'last_close={bars[-1].close}', flush=True)
    if args.dry_run:
        print('[benchmark] dry-run: no database write', flush=True)
        return 0
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=20000, appname='quantaxis-benchmark')
    try:
        repo = repo_cls(client.quantaxis)
        if not args.no_initialize:
            repo.initialize()
        receipt = repo.save(bars, source='tencent', observed_at=bars[0].observed_at)
        readback = repo.bars(args.benchmark, end_date=args.end, limit=21)
        print(f"[benchmark] run_id={receipt['_id']} saved={receipt['saved_count']} "
              f'readback={len(readback)} last={readback[-1]["bar_time"]} '
              f'close={readback[-1]["close"]}', flush=True)
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
