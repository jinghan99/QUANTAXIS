"""Run the daily VPA scan synchronously for verification/admin use."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run._bootstrap import configure_backend


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', choices=('dev', 'prod'), default='dev')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--as-of')
    parser.add_argument('--security', action='append', default=[])
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--lookback-days', type=int, default=420)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    if not args.write:
        parser.error('--write is required; the scan persists a receipt per security')
    configure_backend(args.env, args.database_config)
    import socket
    from QUANTAXIS.QAFetch.trading_calendar import MongoTradingCalendar
    from QUANTAXIS.QAFetch.vpa.inputs import MongoVPAInputs
    from QUANTAXIS.QASU.vpa.scan_repository import ScanRepository
    from QUANTAXIS.QAStrategy.vpa import VPAParameters, contracts
    from QUANTAXIS.QAStrategy.vpa.scanner import DailyVpaScanner
    from QUANTAXIS.QAStrategy.vpa.service import code_version
    from QUANTAXIS.QAUtil.QASetting import QASETTING
    database = QASETTING.client.quantaxis
    parameters = VPAParameters.load()
    inputs = MongoVPAInputs(database, contracts, calendar=MongoTradingCalendar(database))
    repository = ScanRepository(database, environment=args.env)
    repository.initialize()
    scanner = DailyVpaScanner(inputs, repository, parameters,
                              code_version=code_version(), owner_host=socket.gethostname(),
                              workers=args.workers, lookback_days=args.lookback_days)
    try:
        receipt = scanner.run(as_of_date=args.as_of, securities=args.security or None,
                              limit=args.limit)
    finally:
        scanner.close()
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)
    return 0 if receipt['status'] in ('completed', 'partial') else 1


if __name__ == '__main__':
    raise SystemExit(main())
