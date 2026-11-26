"""Idempotent, insert-only MongoDB persistence for Alpha300 daily bars.

Existing ``stock_day`` rows are never overwritten: keys already present for a
trading date are reported as ``skipped_existing``.  A concurrent writer can
only make the insert collide, in which case the duplicate key is counted as
``duplicate_race`` and the run remains safe to repeat.

Only pymongo is imported here; see the README for why the caller loads this
module without importing :mod:`QUANTAXIS`.
"""
from __future__ import annotations

import time

from pymongo.errors import BulkWriteError, PyMongoError

SAMPLE_SIZE = 20


class WriterError(RuntimeError):
    """A write or readback check failed."""


class Alpha300Repository:
    def __init__(self, database, collection: str = 'stock_day', batch_size: int = 2000,
                 timeout_ms: int = 60000, retries: int = 3, retry_delay: float = 1.0):
        if batch_size < 1:
            raise ValueError('batch_size must be positive')
        self.db = database
        self.collection = collection
        self.batch_size = int(batch_size)
        self.timeout_ms = int(timeout_ms)
        self.retries = max(1, int(retries))
        self.retry_delay = float(retry_delay)

    @property
    def collection_handle(self):
        return self.db[self.collection]

    def _retry(self, operation, label: str):
        last = None
        for attempt in range(self.retries):
            try:
                return operation()
            except PyMongoError as exc:
                last = exc
                if attempt + 1 < self.retries:
                    time.sleep(self.retry_delay)
        raise WriterError(f'MongoDB 操作失败 {label}: {type(last).__name__}: {last}') from last

    def existing_keys(self, day: str) -> set[tuple[str, str]]:
        rows = self._retry(
            lambda: list(self.collection_handle.find(
                {'date': day}, {'_id': 0, 'market': 1, 'code': 1},
                max_time_ms=self.timeout_ms)), f'existing_keys {day}')
        return {(row['market'], row['code']) for row in rows}

    def day_count(self, day: str) -> int:
        return int(self._retry(
            lambda: self.collection_handle.count_documents(
                {'date': day}, maxTimeMS=self.timeout_ms), f'count {day}'))

    def insert_missing(self, day: str, documents: list[dict], verify: bool = True) -> dict:
        if not isinstance(documents, list) or not documents:
            raise ValueError('documents must be a non-empty list')
        existing = self.existing_keys(day)
        before_count = len(existing)
        pending = [document for document in documents
                   if (document['market'], document['code']) not in existing]
        skipped_existing = len(documents) - len(pending)
        inserted = 0
        duplicate_race = 0
        for start in range(0, len(pending), self.batch_size):
            chunk = pending[start:start + self.batch_size]
            try:
                result = self.collection_handle.insert_many(chunk, ordered=False)
                inserted += len(result.inserted_ids)
            except BulkWriteError as exc:
                details = exc.details or {}
                errors = details.get('writeErrors', [])
                unexpected = [error for error in errors if error.get('code') != 11000]
                if unexpected:
                    raise WriterError(
                        f'{day} 写入出现非重复键错误: {unexpected[:3]}') from exc
                inserted += int(details.get('nInserted') or 0)
                duplicate_race += len(errors)
            except PyMongoError as exc:
                # A retry is safe because the next run skips inserted keys.
                raise WriterError(
                    f'{day} 批量写入失败: {type(exc).__name__}: {exc}') from exc

        receipt = {'day': day, 'requested': len(documents),
                   'skipped_existing': skipped_existing, 'attempted': len(pending),
                   'inserted': inserted, 'duplicate_race': duplicate_race,
                   'day_count_before': before_count}
        if verify:
            receipt.update(self.verify(day, pending))
        after_count = self.day_count(day)
        receipt['day_count_after'] = after_count
        receipt['count_consistent'] = after_count == before_count + inserted
        return receipt

    def verify(self, day: str, pending: list[dict]) -> dict:
        """Read back a bounded sample of the rows this run attempted to insert."""
        sample = pending[:SAMPLE_SIZE]
        if not sample:
            return {'sampled': 0, 'missing': [], 'mismatched': []}
        keys = [{'market': item['market'], 'code': item['code']} for item in sample]
        stored = self._retry(
            lambda: list(self.collection_handle.find(
                {'date': day, '$or': keys},
                {'_id': 0, 'market': 1, 'code': 1, 'close': 1, 'vol': 1, 'amount': 1},
                max_time_ms=self.timeout_ms)), f'verify {day}')
        by_key = {(row['market'], row['code']): row for row in stored}
        missing, mismatched = [], []
        for expected in sample:
            key = (expected['market'], expected['code'])
            actual = by_key.get(key)
            if actual is None:
                missing.append(f'{key[0]}:{key[1]}')
                continue
            differences = [
                field for field, tolerance in (('close', 5e-9), ('vol', 1e-9), ('amount', 1e-6))
                if abs(float(actual.get(field) or 0.0) - float(expected[field])) > tolerance
            ]
            if differences:
                mismatched.append({'security': f'{key[0]}:{key[1]}',
                                   'fields': differences,
                                   'stored': {field: actual.get(field) for field in differences},
                                   'expected': {field: expected[field] for field in differences}})
        if missing or mismatched:
            raise WriterError(
                f'{day} 读回校验失败: missing={missing[:5]} mismatched={mismatched[:3]}')
        return {'sampled': len(sample), 'missing': missing, 'mismatched': mismatched}
