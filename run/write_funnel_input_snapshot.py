"""Write a frozen funnel input snapshot to MongoDB.

Reads the source PostgreSQL research snapshot, builds explicit contracts and
stores them under a new snapshot_id in isolated funnel collections. It does not
run a scan, modify market collections or start a service.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time
from decimal import Decimal
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHANGHAI = ZoneInfo('Asia/Shanghai')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default='2026-11-02')
    parser.add_argument('--decision-time', default='')
    parser.add_argument('--limit', type=int, default=500)
    parser.add_argument('--include', default='')
    parser.add_argument('--dsn', default=os.getenv('QA_SOURCE_PG_DSN', ''))
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--parameters', type=Path)
    parser.add_argument('--snapshot-id', default='')
    parser.add_argument('--volume-ratio-mode', choices=('kline', 'neutral'), default='kline')
    parser.add_argument('--fundamental-mode', choices=('external', 'source_missing'), default='external')
    parser.add_argument('--board-flow-mode', choices=('member_aggregate', 'snapshot'),
                        default='snapshot',
                        help='snapshot=real board money only; member_aggregate=source parity proxy')
    parser.add_argument('--board-flow-source', default='',
                        help='explicit snapshot source (required for snapshot mode)')
    parser.add_argument('--allow-intraday-board-flow', action='store_true',
                        help='explicitly accept a same-day pre-close board flow snapshot')
    parser.add_argument('--replace', action='store_true')
    return parser.parse_args()


def load_names(config_path: Path | None) -> dict[str, str]:
    try:
        from run._bootstrap import load_database_uri
        from pymongo import MongoClient
        uri = load_database_uri(config_path)
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                             socketTimeoutMS=10000, appname='quantaxis-funnel-snapshot')
        try:
            return {row['code']: row.get('name', '') for row in
                    client.quantaxis.stock_list.find({}, {'_id': 0, 'code': 1, 'name': 1})}
        finally:
            client.close()
    except Exception as exc:
        print(f'[names] unavailable, using codes: {type(exc).__name__}: {exc}', flush=True)
        return {}


def main() -> int:
    args = parse_args()
    from run._bootstrap import load_database_uri
    from run._funnel_packages import component, load_funnel_packages
    from pymongo import MongoClient

    packages = load_funnel_packages()
    FunnelParameters = packages['QAStrategy'].FunnelParameters
    source = component(packages, 'QAFetch', 'source_pg')
    adapter = component(packages, 'QAStrategy', 'source_pg_adapter')
    model = component(packages, 'QAStrategy', 'model')
    model_source = component(packages, 'QAFetch', 'model').ModelArtifactSource
    features = component(packages, 'QAIndicator', 'features').feature_frame
    codec = component(packages, 'QAStrategy', 'snapshot')
    repository_cls = component(packages, 'QASU', 'input_snapshot').InputSnapshotRepository

    as_of = date.fromisoformat(args.as_of)
    decision = (datetime.fromisoformat(args.decision_time) if args.decision_time
                else datetime.combine(as_of, time(20, 0), SHANGHAI))
    if decision.tzinfo is None:
        decision = decision.replace(tzinfo=SHANGHAI)
    parameters = (FunnelParameters.load(args.parameters) if args.parameters
                  else FunnelParameters.load())
    names = load_names(args.database_config)
    reader = source.SourcePgReader(source.SourcePgConfig(dsn=args.dsn or None,
                                                          host='192.168.1.35'))
    board_client = None
    board_flow_reader = None
    if args.board_flow_mode == 'snapshot':
        if not args.board_flow_source.strip():
            print('[snapshot] --board-flow-source is required for snapshot mode', flush=True)
            reader.close()
            return 1
        from pymongo import MongoClient
        board_client = MongoClient(load_database_uri(args.database_config),
                                   serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                                   socketTimeoutMS=20000,
                                   appname='quantaxis-funnel-board-flow')
        snapshot_module = component(packages, 'QAFetch', 'board_flow_snapshot')
        board_flow_reader = snapshot_module.BoardFlowSnapshotReader(
            board_client.quantaxis, source=args.board_flow_source)
    inputs = adapter.SourcePgFunnelInputs(
        reader, parameters=parameters,
        model=model.FrozenXgbModel(model_source(), features),
        feature_builder=features, as_of_date=as_of, decision_time=decision,
        universe_limit=args.limit, name_map=names,
        extra_securities=tuple(x.strip() for x in args.include.split(',') if x.strip()),
        volume_ratio_mode=args.volume_ratio_mode,
        fundamental_mode=args.fundamental_mode,
        board_flow_mode=args.board_flow_mode,
        board_flow_reader=board_flow_reader,
        require_after_close=not args.allow_intraday_board_flow)
    try:
        context, market, stocks = inputs.load('snapshot-build', Decimal('1000000'))
    except Exception as exc:
        print(f'[snapshot] input unavailable: {type(exc).__name__}: {exc}', flush=True)
        return 1
    finally:
        if board_client is not None:
            board_client.close()
    snapshot_id = args.snapshot_id or (
        f"funnel-input-{as_of.isoformat()}-{datetime.now(SHANGHAI).strftime('%Y%m%d%H%M%S')}")
    client = MongoClient(load_database_uri(args.database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=20000,
                         appname='quantaxis-funnel-snapshot')
    try:
        repo = repository_cls(
            client.quantaxis,
            encode_context=codec.encode_context, encode_market=codec.encode_market,
            encode_stock=codec.encode_stock, decode_context=codec.decode_context,
            decode_market=codec.decode_market, decode_stock=codec.decode_stock)
        meta = repo.save(
            snapshot_id, context, market, stocks,
            input_report=inputs.last_report,
            parameter_version=parameters.version, parameter_hash=parameters.hash,
            replace=args.replace)
    except Exception as exc:
        print(f'[snapshot] write failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    finally:
        client.close()
        reader.close()
    print(f"snapshot_id={meta['_id']} as_of={meta['as_of_date']} stocks={meta['stock_count']}")
    print(f"membership_date={inputs.last_report.get('membership_date')} "
          f"amount_floor_yi={inputs.last_report.get('amount_floor_yi')}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
