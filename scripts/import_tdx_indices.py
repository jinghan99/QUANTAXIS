"""Backfill/append the four market-overview index daily bars from TDX.

Read-only fetch, insert-only write. Existing ``index_day`` rows (including the
Alpha300 history) are never overwritten. Defaults to a dry run; pass ``--apply``
to persist. The same fetch/upsert path is used by the weekday 16:40 job.

Units are normalised to the stored convention: ``volume`` is shares
(TDX 100-lot value × 10000) and ``amount`` stays CNY.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', required=True, help='inclusive YYYY-MM-DD')
    parser.add_argument('--end', required=True, help='inclusive YYYY-MM-DD')
    parser.add_argument('--symbols', nargs='*', default=None,
                        help='index symbols; default is the four headline indices')
    parser.add_argument('--apply', action='store_true', help='persist; default is dry-run')
    args = parser.parse_args()

    from pymongo import MongoClient
    from run._bootstrap import configure_backend

    # QUANTAXIS import-time state needs the configured URI before the import.
    configure_backend('dev')
    from QUANTAXIS.QAFetch.tdx_index import fetch_index_day
    from QUANTAXIS.QASU.index_daily import IndexDailyRepository

    rows, coverage = fetch_index_day(symbols=args.symbols, start=args.start, end=args.end)
    counts = {}
    for row in rows:
        counts[row['symbol']] = counts.get(row['symbol'], 0) + 1
    print('fetched', len(rows), 'rows', counts, 'endpoint', coverage['endpoint'])
    for row in rows[-8:]:
        print(row['date'], row['symbol'], row['close'], row['volume'], row['amount'])

    if not args.apply:
        print('dry-run; pass --apply to write')
        return 0

    client = MongoClient(os.environ['MONGODB_URI'], serverSelectionTimeoutMS=10000,
                         socketTimeoutMS=60000)
    try:
        receipt = IndexDailyRepository(client.quantaxis).upsert(rows)
        print('receipt', receipt)
    finally:
        client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
