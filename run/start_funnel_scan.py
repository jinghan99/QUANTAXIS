"""Run a bounded research funnel scan from the source PostgreSQL snapshot.

This is a CLI composition entry, not the web service. It reads source data,
builds explicit contracts, runs the pure funnel scanner and writes a local
evidence bundle under ``samples/funnel``. It does not write market data, start
a server, place orders or deploy anything.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHANGHAI = ZoneInfo('Asia/Shanghai')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default='2026-10-30')
    parser.add_argument('--decision-time', default='')
    parser.add_argument('--limit', type=int, default=200)
    parser.add_argument('--include', default='', help='comma-separated extra security IDs')
    parser.add_argument('--technical-window', type=int, default=0,
                        help='0=contract window; 100=source parity window')
    parser.add_argument('--technical-minimum-bars', type=int, default=200)
    parser.add_argument('--profile-mode', choices=('computed', 'neutral'), default='computed')
    parser.add_argument('--volume-ratio-mode', choices=('kline', 'neutral'), default='kline')
    parser.add_argument('--fundamental-mode', choices=('external', 'source_missing'), default='external')
    parser.add_argument('--board-flow-mode', choices=('member_aggregate', 'snapshot'),
                        default='snapshot',
                        help='snapshot=real board money only; member_aggregate=source parity proxy')
    parser.add_argument('--board-flow-source', default='',
                        help='explicit snapshot source (required for snapshot mode)')
    parser.add_argument('--allow-intraday-board-flow', action='store_true',
                        help='explicitly accept a same-day pre-close board flow snapshot')
    parser.add_argument('--source', choices=('pg', 'mongo'), default='pg',
                        help='pg=source PostgreSQL snapshot; mongo=MongoDB funnel collections')
    parser.add_argument('--bar-snapshot-id', default='',
                        help='explicit funnel_bar_snapshots _id for Mongo source')
    parser.add_argument('--dsn', default=os.getenv('QA_SOURCE_PG_DSN', ''))
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--parameters', type=Path)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'samples/funnel')
    parser.add_argument('--no-save', action='store_true')
    return parser.parse_args()


def load_names(config_path: Path | None) -> dict[str, str]:
    try:
        from run._bootstrap import load_database_uri
        from pymongo import MongoClient
        uri = load_database_uri(config_path)
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                             socketTimeoutMS=10000, appname='quantaxis-funnel-source-scan')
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
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages()
    FunnelParameters = packages['QAStrategy'].FunnelParameters
    FunnelScanner = packages['QAStrategy'].FunnelScanner
    reader_module = component(packages, 'QAFetch', 'source_pg')
    adapter_module = component(packages, 'QAStrategy', 'source_pg_adapter')
    model_module = component(packages, 'QAStrategy', 'model')
    model_source = component(packages, 'QAFetch', 'model').ModelArtifactSource
    feature_frame = component(packages, 'QAIndicator', 'features').feature_frame
    indicators = component(packages, 'QAIndicator', 'indicators')
    quality = component(packages, 'QAStrategy', 'result_quality')

    as_of = date.fromisoformat(args.as_of)
    decision = (datetime.fromisoformat(args.decision_time) if args.decision_time
                else datetime.combine(as_of, time(20, 0), SHANGHAI))
    if decision.tzinfo is None:
        decision = decision.replace(tzinfo=SHANGHAI)
    parameters = (FunnelParameters.load(args.parameters) if args.parameters
                  else FunnelParameters.load())
    names = load_names(args.database_config)
    model = model_module.FrozenXgbModel(model_source(), feature_frame)
    board_flow_reader = None
    board_client = None
    mongo_client = None
    if args.source == 'mongo':
        if args.board_flow_mode != 'snapshot':
            print('[scan] Mongo source requires --board-flow-mode snapshot', flush=True)
            return 1
        if not args.board_flow_source.strip():
            print('[scan] --board-flow-source is required for snapshot mode', flush=True)
            return 1
        from run._bootstrap import load_database_uri
        from pymongo import MongoClient
        mongo_client = MongoClient(load_database_uri(args.database_config),
                                   serverSelectionTimeoutMS=5000,
                                   connectTimeoutMS=5000, socketTimeoutMS=30000,
                                   appname='quantaxis-funnel-mongo-source')
        mongo_module = component(packages, 'QAFetch', 'mongo_source')
        reader = mongo_module.MongoFunnelReader(
            mongo_client.quantaxis, board_flow_source=args.board_flow_source,
            qfq_snapshot_id=args.bar_snapshot_id or None)
        snapshot_module = component(packages, 'QAFetch', 'board_flow_snapshot')
        board_flow_reader = snapshot_module.BoardFlowSnapshotReader(
            mongo_client.quantaxis, source=args.board_flow_source)
        source_label = 'MongoDB quantaxis funnel collections'
    else:
        reader = reader_module.SourcePgReader(reader_module.SourcePgConfig(
            dsn=args.dsn or None, host='192.168.1.35'))
        source_label = 'source PostgreSQL research snapshot'
        if args.board_flow_mode == 'snapshot':
            if not args.board_flow_source.strip():
                print('[scan] --board-flow-source is required for snapshot mode', flush=True)
                reader.close()
                return 1
            from run._bootstrap import load_database_uri
            from pymongo import MongoClient
            board_client = MongoClient(load_database_uri(args.database_config),
                                       serverSelectionTimeoutMS=5000,
                                       connectTimeoutMS=5000, socketTimeoutMS=20000,
                                       appname='quantaxis-funnel-board-flow')
            snapshot_module = component(packages, 'QAFetch', 'board_flow_snapshot')
            board_flow_reader = snapshot_module.BoardFlowSnapshotReader(
                board_client.quantaxis, source=args.board_flow_source)
    inputs = adapter_module.SourcePgFunnelInputs(
        reader, parameters=parameters, model=model, feature_builder=feature_frame,
        as_of_date=as_of, decision_time=decision, universe_limit=args.limit, name_map=names,
        extra_securities=tuple(x.strip() for x in args.include.split(',') if x.strip()),
        volume_ratio_mode=args.volume_ratio_mode,
        fundamental_mode=args.fundamental_mode,
        board_flow_mode=args.board_flow_mode,
        board_flow_reader=board_flow_reader,
        require_after_close=not args.allow_intraday_board_flow)
    prefix = 'funnel-mongo' if args.source == 'mongo' else 'funnel-source-pg'
    run_id = f"{prefix}-{as_of.isoformat()}-{datetime.now(SHANGHAI).strftime('%Y%m%d%H%M%S')}"
    try:
        context, market, stocks = inputs.load(run_id, Decimal('1000000'))
    except Exception as exc:
        print(f'[scan] input unavailable: {type(exc).__name__}: {exc}', flush=True)
        return 1
    finally:
        if board_client is not None:
            board_client.close()
        if mongo_client is not None:
            mongo_client.close()
    scanner = FunnelScanner(parameters, indicators=indicators,
                            technical_window=args.technical_window or None,
                            technical_minimum_bars=args.technical_minimum_bars,
                                profile_mode=args.profile_mode)
    result = scanner.run(context, market, stocks,
                         amount_floor_yi=inputs.last_report.get('amount_floor_yi'))
    payload = {
        'run_id': run_id,
        'as_of_date': as_of.isoformat(),
        'decision_time': decision.isoformat(),
        'status': result.status,
        'mode': result.mode,
        'production_eligible': False,
        'parameter_version': parameters.version,
        'parameter_hash': parameters.hash,
        'source': source_label,
        'source_mode': args.source,
        'input_report': inputs.last_report,
        'result': result.to_dict(),
    }
    quality_errors = quality.validate_scan_payload(payload)
    if quality_errors:
        print('[quality] FAILED: ' + '; '.join(quality_errors[:10]), flush=True)
        return 1
    print(f"run_id={run_id} status={result.status} candidates={len(result.candidates)} quality=ok")
    for candidate in result.candidates[:20]:
        scores = candidate.scores
        print(candidate.signal, candidate.security_id, candidate.name, candidate.sector,
              f"total={scores.get('total')} macro={scores.get('macro')} "
              f"sector={scores.get('sector')} fund={scores.get('fundamental')} "
              f"tech={scores.get('technical')} prob={scores.get('probability')} "
              f"potential={scores.get('potential')}")
    if not args.no_save:
        output = args.output_dir / run_id
        output.mkdir(parents=True, exist_ok=True)
        (output / 'result.json').write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        write_markdown(output / 'summary.md', payload)
        print(f'evidence={output}')
    return 0 if result.status in ('completed', 'partial') else 1


def write_markdown(path: Path, payload: dict) -> None:
    result = payload['result']
    report = payload['input_report']
    lines = [
        f"# 漏斗扫描结果 {payload['as_of_date']}",
        '',
        f"- run_id: `{payload['run_id']}`",
        f"- status: `{payload['status']}`",
        f"- mode: `{payload['mode']}` / production_eligible: `false`",
        f"- parameter: `{payload['parameter_version']}` `{payload['parameter_hash']}`",
        f"- source: {payload['source']}",
        f"- selected/loaded: {report.get('selected')} / {report.get('loaded')}",
        f"- phase: `{report.get('phase')}`; coverage: `{report.get('coverage')}`",
        f"- allowed sectors: {', '.join(report.get('allowed_sectors', []))}",
        f"- board_flow_mode: `{report.get('board_flow_mode')}`"
        f"{' source=' + str(report.get('board_flow_source')) if report.get('board_flow_source') else ''}"
        f"{' phase=' + str(report.get('board_flow_phase')) if report.get('board_flow_phase') else ''}",
        '',
    ]
    if report.get('board_flow_mode') == 'snapshot':
        lines.append('> 研究扫描：板块资金为显式真实板块资金快照；'
                     '未匹配板块明确不可用，不回退成员 K 线聚合。不构成交易准入。')
    else:
        lines.append('> 研究扫描：板块资金为成员 K 线聚合研究估计，不是交易所主力资金真值；'
                     '不构成交易准入。')
    lines.extend([
        '',
        '| signal | security_id | name | sector | total | macro | sector | fund | tech | probability | potential |',
        '|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|',
    ])
    for c in result.get('candidates', [])[:40]:
        s = c.get('scores', {})
        lines.append(
            f"| {c.get('signal')} | {c.get('security_id')} | {c.get('name')} | {c.get('sector')} | "
            f"{s.get('total')} | {s.get('macro')} | {s.get('sector')} | {s.get('fundamental')} | "
            f"{s.get('technical')} | {s.get('probability')} | {s.get('potential')} |")
    lines.extend(['', '## 候选原因', ''])
    for c in result.get('candidates', []):
        if c.get('signal') in ('buy', 'watch'):
            lines.append(f"- **{c['signal']} {c['security_id']} {c['name']}**: " +
                         '; '.join(c.get('reasons', [])[:8]))
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    raise SystemExit(main())
