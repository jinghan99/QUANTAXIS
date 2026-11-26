"""Run the funnel scanner from a frozen MongoDB input snapshot."""
from __future__ import annotations

import argparse
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot-id', default='')
    parser.add_argument('--as-of', default='')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--parameters', type=Path)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'samples/funnel')
    parser.add_argument('--technical-window', type=int, default=0)
    parser.add_argument('--technical-minimum-bars', type=int, default=200)
    parser.add_argument('--profile-mode', choices=('computed', 'neutral'), default='computed')
    parser.add_argument('--no-save', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._bootstrap import load_database_uri
    from run._funnel_packages import component, load_funnel_packages
    from pymongo import MongoClient

    packages = load_funnel_packages()
    FunnelParameters = packages['QAStrategy'].FunnelParameters
    FunnelScanner = packages['QAStrategy'].FunnelScanner
    indicators = component(packages, 'QAIndicator', 'indicators')
    codec = component(packages, 'QAStrategy', 'snapshot')
    repository_cls = component(packages, 'QASU', 'input_snapshot').InputSnapshotRepository
    inputs_cls = component(packages, 'QAFetch', 'inputs').MongoSnapshotInputs
    quality = component(packages, 'QAStrategy', 'result_quality')
    parameters = (FunnelParameters.load(args.parameters) if args.parameters
                  else FunnelParameters.load())
    snapshot_id = args.snapshot_id or None
    as_of = args.as_of or None
    client = MongoClient(load_database_uri(args.database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=20000,
                         appname='quantaxis-funnel-mongo-scan')
    try:
        repo = repository_cls(
            client.quantaxis,
            encode_context=codec.encode_context, encode_market=codec.encode_market,
            encode_stock=codec.encode_stock, decode_context=codec.decode_context,
            decode_market=codec.decode_market, decode_stock=codec.decode_stock)
        inputs = inputs_cls(repo, snapshot_id=snapshot_id, as_of_date=as_of)
        preflight = inputs.preflight(as_of)
        if not preflight.get('ready'):
            print(f"[mongo-scan] unavailable: {preflight.get('blocking_reasons')}", flush=True)
            return 1
        context, market, stocks = inputs.load(
            {'as_of_date': preflight['as_of_date'], 'budget_yuan': '1000000'},
            f"mongo-{preflight['snapshot_id']}", parameters)
        scanner = FunnelScanner(parameters, indicators=indicators,
                                technical_window=args.technical_window or None,
                                technical_minimum_bars=args.technical_minimum_bars,
                                profile_mode=args.profile_mode)
        result = scanner.run(
            context, market, stocks,
            amount_floor_yi=(preflight.get('input_report') or {}).get('amount_floor_yi'))
    except Exception as exc:
        print(f'[mongo-scan] failed: {type(exc).__name__}: {exc}', flush=True)
        return 1
    finally:
        client.close()
    payload = {
        'run_id': context.run_id,
        'snapshot_id': preflight['snapshot_id'],
        'as_of_date': context.as_of_date.isoformat(),
        'decision_time': context.decision_time.isoformat(),
        'status': result.status,
        'mode': result.mode,
        'production_eligible': False,
        'parameter_version': parameters.version,
        'parameter_hash': parameters.hash,
        'source': 'MongoDB frozen input snapshot',
        'input_report': preflight,
        'result': result.to_dict(),
    }
    errors = quality.validate_scan_payload(payload)
    if errors:
        print('[quality] FAILED: ' + '; '.join(errors[:10]), flush=True)
        return 1
    print(f"snapshot_id={preflight['snapshot_id']} status={result.status} "
          f"candidates={len(result.candidates)} quality=ok")
    for candidate in result.candidates[:20]:
        print(candidate.signal, candidate.security_id, candidate.name, candidate.sector,
              candidate.scores.get('total'), candidate.scores.get('potential'))
    if not args.no_save:
        output = args.output_dir / f"funnel-mongo-{preflight['snapshot_id']}"
        output.mkdir(parents=True, exist_ok=True)
        (output / 'result.json').write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'evidence={output}')
    return 0 if result.status in ('completed', 'partial') else 1


if __name__ == '__main__':
    raise SystemExit(main())
