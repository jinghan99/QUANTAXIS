"""Explicit board fund-flow collection CLI.

Reads one selected source and saves raw + normalized snapshots into isolated
MongoDB collections. It does not run a strategy, touch stock_day/qfq or start a
scheduler/service. Source selection is explicit; there is no silent fallback.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=('sina', 'eastmoney'), required=True)
    parser.add_argument('--board-types', default='industry,concept')
    parser.add_argument('--limit', type=int, default=200)
    parser.add_argument('--proxy', default='')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--no-initialize', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages(('QAFetch', 'QASU'))
    fetch = component(packages, 'QAFetch', 'board_flow')
    repo_cls = component(packages, 'QASU', 'board_flow').BoardFlowRepository
    board_types = tuple(item.strip() for item in args.board_types.split(',') if item.strip())
    try:
        rows = fetch.collect_board_flow(
            args.source, board_types=board_types, limit=args.limit,
            proxy=args.proxy or None)
    except Exception as exc:
        print(f'[board-flow] collection failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    print(f'[board-flow] source={args.source} rows={len(rows)} '
          f'types={sorted({row.board_type for row in rows})}')
    for row in rows[:10]:
        print(f'  {row.board_type:8s} {row.board_name:20s} '
              f'net={row.main_net_inflow} ratio={row.main_net_inflow_ratio_pct}')
    if args.dry_run:
        print('[board-flow] dry-run: no database write')
        return 0
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=20000,
                         appname='quantaxis-board-flow')
    try:
        repo = repo_cls(client.quantaxis)
        if not args.no_initialize:
            repo.initialize()
        quality = ('partial' if any(row.trade_date is None for row in rows) else 'ok')
        receipt = repo.save(rows, source=args.source, observed_at=rows[0].observed_at,
                            source_quality=quality)
        readback = repo.latest(as_of_date=receipt['as_of_date'], source=args.source)
        print(f"[board-flow] run_id={receipt['_id']} as_of={receipt['as_of_date']} "
              f"saved={receipt['saved_count']} readback={len(readback)} "
              f"source_quality={receipt['source_quality']}")
        print(f'[board-flow] sample={readback[:2]}')
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
