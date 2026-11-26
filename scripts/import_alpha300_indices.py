"""Import Alpha300 index daily bars from the NFS dataset into MongoDB.

Source layout (read-only): ``<root>/1_kline_data/index_daily/dt=YYYYMMDD/data.parquet``.
Only the four headline indices used by the market overview are imported by
default; pass ``--all`` to import every index in the dataset.

Units are normalised to the project convention:
- ``volume`` stays in shares (Alpha300 uses shares)
- ``amount`` is converted from 万元 to CNY
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_ROOT = Path(os.getenv('ALPHA300_ROOT', r'Z:\workspace\LightGBM_Alpha300'))
HEADLINE = ('000001.SH', '399001.SZ', '899050.BJ', '399006.SZ')
NAMES = {
    '000001.SH': '上证指数',
    '399001.SZ': '深证成指',
    '899050.BJ': '北证50',
    '399006.SZ': '创业板指',
}


def index_partitions(root: Path, days: int | None):
    folder = root / '1_kline_data' / 'index_daily'
    if not folder.is_dir():
        raise SystemExit(f'index_daily folder not found: {folder}')
    partitions = sorted(p for p in folder.iterdir() if p.is_dir() and p.name.startswith('dt='))
    if days:
        partitions = partitions[-days:]
    if not partitions:
        raise SystemExit('no index_daily partitions found')
    return partitions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--days', type=int, default=400,
                        help='import only the latest N partitions; 0 imports all')
    parser.add_argument('--all', action='store_true', help='import every index, not just the four headline ones')
    parser.add_argument('--apply', action='store_true', help='persist; default is dry-run')
    args = parser.parse_args()

    import pandas as pd
    from pymongo import MongoClient, UpdateOne
    from run._bootstrap import configure_backend

    configure_backend('dev')
    client = MongoClient(os.environ['MONGODB_URI'], serverSelectionTimeoutMS=10000, socketTimeoutMS=60000)
    collection = client.quantaxis.index_day
    collection.create_index([('symbol', 1), ('date', 1)], name='symbol_1_date_1', unique=True)

    partitions = index_partitions(args.root, args.days or None)
    wanted = None if args.all else set(HEADLINE)
    operations = []
    imported = 0
    for position, partition in enumerate(partitions, 1):
        parquet = partition / 'data.parquet'
        if not parquet.is_file():
            continue
        frame = pd.read_parquet(parquet)
        if wanted is not None:
            frame = frame[frame['symbol'].isin(wanted)]
        for row in frame.itertuples(index=False):
            symbol = str(row.symbol)
            code, _, market = symbol.partition('.')
            if market not in ('SH', 'SZ', 'BJ'):
                continue
            day = str(row.time)[:10]
            try:
                observed = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            document = {
                'date': day, 'date_stamp': observed.timestamp(), 'symbol': symbol,
                'market': market, 'code': code, 'name': NAMES.get(symbol),
                'open': float(row.open), 'high': float(row.high),
                'low': float(row.low), 'close': float(row.close),
                'volume': float(row.volume), 'amount': float(row.amount) * 10000.0,
                'category': getattr(row, 'Category', None),
                'source': 'alpha300_index_daily', 'source_file': str(parquet),
                'ingested_at': datetime.now(timezone.utc).isoformat(),
                'units': {'price': 'CNY', 'volume': 'shares', 'amount': 'CNY'},
            }
            operations.append(UpdateOne({'symbol': symbol, 'date': day}, {'$set': document}, upsert=True))
            imported += 1
        if position % 50 == 0:
            print(f'read {position}/{len(partitions)} partitions, rows={imported}', flush=True)

    print(f'partitions={len(partitions)} rows={imported} apply={args.apply}', flush=True)
    if args.apply and operations:
        result = collection.bulk_write(operations, ordered=False)
        print('upserted', result.upserted_count, 'modified', result.modified_count, flush=True)
    print('index_day count', collection.estimated_document_count(), flush=True)
    client.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
