"""Persist validated TDX index daily bars into ``index_day``.

Writes are insert-only (``$setOnInsert``): an existing row, including the
Alpha300 history through 2026-10-23, is never overwritten by this module. A
re-run therefore stays idempotent and an overlapping date is reported as
skipped instead of silently changing its source or units.
"""
from __future__ import annotations


class IndexDailyRepository:
    """Insert-only upsert with an explicit readback receipt."""

    def __init__(self, database):
        self.db = database

    def upsert(self, rows):
        if not rows:
            raise ValueError('No index rows to write.')
        inserted, inserted_keys = 0, set()
        for row in rows:
            key = {'symbol': row['symbol'], 'date': row['date']}
            result = self.db.index_day.update_one(key, {'$setOnInsert': row}, upsert=True)
            if result.upserted_id is not None:
                inserted += 1
                inserted_keys.add((row['symbol'], row['date']))
        keys = [{'symbol': row['symbol'], 'date': row['date']} for row in rows]
        stored = list(self.db.index_day.find(
            {'$or': keys}, {'_id': 0, 'symbol': 1, 'date': 1, 'close': 1},
            max_time_ms=15000))
        expected = {(row['symbol'], row['date']): row['close'] for row in rows}
        # Only rows actually inserted by this call are value-checked. Existing
        # rows are intentionally left untouched (insert-only), so a different
        # source's close is not treated as a write failure.
        mismatched = [
            {'symbol': item['symbol'], 'date': item['date'], 'stored_close': item.get('close')}
            for item in stored
            if (item['symbol'], item['date']) in inserted_keys
            and abs(float(item.get('close') or 0) - expected[(item['symbol'], item['date'])]) > 0.005
        ]
        missing = sorted(set(expected) - {(item['symbol'], item['date']) for item in stored})
        dates = sorted({row['date'] for row in rows})
        receipt = {
            'requested': len(rows),
            'inserted': inserted,
            'skipped': len(rows) - inserted,
            'verified': len(stored),
            'missing': [f'{symbol} {day}' for symbol, day in missing],
            'mismatched': mismatched,
            'symbols': sorted({row['symbol'] for row in rows}),
            'first_date': dates[0],
            'last_date': dates[-1],
        }
        if missing or mismatched:
            raise ValueError('Index readback failed: ' + repr(receipt))
        return receipt
