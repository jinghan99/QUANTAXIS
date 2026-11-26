"""Collect Sina board definitions, current members and board fund flow.

One explicit source selection, no automatic fallback. The CLI writes isolated
``funnel_board_*`` and ``board_flow_*`` collections; it does not touch shared
market bars, accounts or the source PostgreSQL snapshot.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=('sina',), required=True)
    parser.add_argument('--board-types', default='industry,concept')
    parser.add_argument('--limit', type=int, default=300,
                        help='maximum board rows per board type')
    parser.add_argument('--limit-per-board', type=int, default=10000)
    parser.add_argument('--proxy', default='')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--no-flow', action='store_true',
                        help='skip board fund-flow persistence')
    parser.add_argument('--no-initialize', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages(('QAFetch', 'QASU'))
    source_module = component(packages, 'QAFetch', 'board_data')
    board_flow_repo_cls = component(packages, 'QASU', 'board_flow').BoardFlowRepository
    board_data_repo_cls = component(packages, 'QASU', 'board_data').BoardDataRepository
    board_types = tuple(item.strip() for item in args.board_types.split(',') if item.strip())
    try:
        flow_rows, definitions, memberships = source_module.collect_board_data(
            source=args.source, board_types=board_types, limit=args.limit,
            limit_per_board=args.limit_per_board, proxy=args.proxy or None)
    except Exception as exc:
        print(f'[board-data] collection failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    observed_at = definitions[0].observed_at
    as_of_dates = {row.as_of_date for row in memberships}
    if len(as_of_dates) != 1:
        print(f'[board-data] mixed membership dates: {sorted(as_of_dates)}', flush=True)
        return 1
    as_of_date = next(iter(as_of_dates))
    boards = sorted({row.board_id for row in definitions})
    print(f'[board-data] source={args.source} as_of={as_of_date} '
          f'definitions={len(definitions)} memberships={len(memberships)} '
          f'boards={len(boards)} flow_rows={len(flow_rows)}', flush=True)
    if args.dry_run:
        print('[board-data] dry-run: no database write', flush=True)
        return 0
    from run._bootstrap import load_database_uri
    from pymongo import MongoClient
    client = MongoClient(load_database_uri(args.database_config),
                         serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                         socketTimeoutMS=30000, appname='quantaxis-board-data')
    run_id = f'bd_{uuid4().hex}'
    try:
        board_repo = board_data_repo_cls(client.quantaxis)
        if not args.no_initialize:
            board_repo.initialize()
        receipt = board_repo.save(
            definitions, memberships, source=args.source, as_of_date=as_of_date,
            observed_at=observed_at, source_quality='ok', run_id=run_id)
        readback = board_repo.memberships(as_of_date=as_of_date)
        print(f"[board-data] run_id={receipt['_id']} definitions={receipt['definition_count']} "
              f"memberships={receipt['membership_count']} readback={len(readback)}",
              flush=True)
        if not args.no_flow:
            flow_repo = board_flow_repo_cls(client.quantaxis)
            if not args.no_initialize:
                flow_repo.initialize()
            flow_quality = ('partial'
                            if any(row.trade_date is None for row in flow_rows) else 'ok')
            flow_receipt = flow_repo.save(
                flow_rows, source=args.source, observed_at=observed_at,
                source_quality=flow_quality, run_id=f'bf_{uuid4().hex}')
            flow_readback = flow_repo.latest(as_of_date=flow_receipt['as_of_date'],
                                             source=args.source)
            print(f"[board-data] flow_run_id={flow_receipt['_id']} "
                  f"saved={flow_receipt['saved_count']} readback={len(flow_readback)} "
                  f"source_quality={flow_receipt['source_quality']}", flush=True)
        print(f'[board-data] sample_definition={board_repo.definitions()[:2]}', flush=True)
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
