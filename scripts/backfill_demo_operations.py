"""Backfill legacy demo account operations with security identity and trading day.

Only touches ``quantaxis.account_operations`` documents for the demo account
``qa_desk_demo`` that were written before the security_id/trading_day fields
were added. Dry-run by default; pass ``--apply`` to persist.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run._bootstrap import configure_backend

ACCOUNT = 'qa_desk_demo'
MODEL = 'backtest'
CODE = re.compile(r'^(SH|SZ|BJ):[0-9]{6}$')
CODE_IN_NOTE = re.compile(r'(SH|SZ|BJ):[0-9]{6}')
SHANGHAI = timezone(timedelta(hours=8))


def trading_day(created_at):
    if not created_at:
        return None
    try:
        moment = datetime.fromisoformat(str(created_at).replace('Z', '+00:00'))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(SHANGHAI).date().isoformat()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='persist the backfill')
    args = parser.parse_args()

    configure_backend('dev')
    from QUANTAXIS.QAUtil.QASetting import QASETTING

    database = QASETTING.client.quantaxis
    latest = database.history.find_one(
        {'account_cookie': ACCOUNT}, {'_id': 0, 'positions': 1},
        sort=[('trading_day', -1)], max_time_ms=15000)
    held = list((latest or {}).get('positions') or {})
    fallback = held[0] if len(held) == 1 else None

    query = {
        'account_cookie': ACCOUNT,
        'model': MODEL,
        'kind': {'$in': ['position_open', 'position_close']},
        'security_id': None,
    }
    rows = list(database.account_operations.find(query, max_time_ms=15000))
    if not rows:
        print('No legacy operations need backfill.')
        return 0

    updated = 0
    for row in rows:
        note = str(row.get('note') or '')
        match = CODE_IN_NOTE.search(note)
        security_id = match.group(0) if match else fallback
        if not security_id or not CODE.fullmatch(security_id):
            print(f"skip {row['_id']}: cannot derive security_id from note={note!r}")
            continue
        day = trading_day(row.get('created_at'))
        if not day:
            print(f"skip {row['_id']}: cannot derive trading_day")
            continue
        print(f"{row['_id']} {row.get('kind')} -> {security_id} {day}")
        if args.apply:
            result = database.account_operations.update_one(
                {'_id': row['_id'], 'security_id': None},
                {'$set': {'security_id': security_id, 'trading_day': day}},
            )
            updated += result.modified_count

    print(f"candidates={len(rows)} {'updated=' + str(updated) if args.apply else 'dry-run'}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
