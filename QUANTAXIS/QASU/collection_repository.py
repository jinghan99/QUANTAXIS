"""MongoDB persistence for bounded, non-destructive collection tasks."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from pymongo import ASCENDING, DESCENDING, ReplaceOne, UpdateOne
from pymongo.errors import DuplicateKeyError, PyMongoError

TERMINAL = ('completed', 'partial', 'failed', 'cancelled', 'unsupported', 'interrupted')
LOGGER = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


class TaskConflict(RuntimeError):
    pass


class CollectionRepository:
    def __init__(self, database, retry_attempts=3, retry_delays=(0.5, 1.0)):
        self.db = database
        self.retry_attempts = max(1, int(retry_attempts))
        self.retry_delays = tuple(float(value) for value in retry_delays)

    def _retry(self, operation):
        """Retry transient MongoDB failures without changing write semantics.

        Every write used by the collector is an idempotent upsert or a status
        update keyed by task/security, so replaying it after a timeout is safe.
        """
        for attempt in range(self.retry_attempts):
            try:
                return operation()
            except PyMongoError as exc:
                if attempt + 1 >= self.retry_attempts:
                    raise
                delay = self.retry_delays[min(attempt, len(self.retry_delays) - 1)]
                LOGGER.warning('MongoDB retry %s/%s after %s: %s',
                               attempt + 1, self.retry_attempts, type(exc).__name__, exc)
                time.sleep(delay)

    def initialize(self):
        """Explicitly called only by the enabled collection startup entry."""
        for name, fields in (
            ('stock_list', ['market', 'code']),
            ('stock_day', ['market', 'code', 'date']),
            ('stock_xdxr', ['security_id', 'event_id']),
            ('stock_day_qfq', ['snapshot_id', 'market', 'code', 'date']),
            ('market_data_task_items', ['task_id', 'market', 'code']),
        ):
            self.db[name].create_index([(field, ASCENDING) for field in fields], unique=True)
        # New period collections may already contain upstream documents without
        # the ``market``/``source`` fields. Restrict the uniqueness contract to
        # this collector's documents and keep legacy rows untouched.
        for name, fields in (
            ('stock_week', ['market', 'code', 'date']),
            ('stock_min', ['market', 'code', 'type', 'datetime']),
        ):
            try:
                self.db[name].create_index(
                    [(field, ASCENDING) for field in fields], unique=True,
                    partialFilterExpression={'source': 'TDX'})
            except PyMongoError as exc:
                LOGGER.warning('Period index on %s left unchanged: %s: %s',
                               name, type(exc).__name__, exc)
        self.db.stock_min.create_index([('type', ASCENDING), ('security_id', ASCENDING)],
                                       name='type_security')
        self.db.stock_min.create_index([('type', ASCENDING), ('date', DESCENDING)],
                                       name='type_date')
        # The partial unique index above is only eligible when the query filters
        # source=TDX. Collector window lookups use market/code/type/datetime
        # without source and previously fell back to the type_security index,
        # scanning every 60-minute document per security (~100x slower).
        self.db.stock_min.create_index(
            [('market', ASCENDING), ('code', ASCENDING), ('type', ASCENDING), ('datetime', ASCENDING)],
            name='market_code_type_datetime')
        self.db.market_data_tasks.create_index('active_key', unique=True,
            partialFilterExpression={'active_key': {'$exists': True}})
        self.db.market_data_tasks.create_index([('created_at', -1)])

    def create(self, task):
        # One active task per period. The single collection worker still runs
        # them serially, so hourly/weekly/daily submissions queue instead of
        # silently skipping each other.
        period = (task.get('parameters') or {}).get('period', 'day')
        active_key = f'stock_collection_{period}'
        try:
            self.db.market_data_tasks.insert_one(dict(task, active_key=active_key))
        except DuplicateKeyError as exc:
            labels = {'day': '日线', 'week': '周线', '60min': '60 分钟', '30min': '30 分钟',
                      '15min': '15 分钟', '5min': '5 分钟', '1min': '1 分钟'}
            label = labels.get(period, period)
            raise TaskConflict(
                f'已有同周期（{label}）采集任务在运行，本次未启动重复任务；请等待当前任务结束后再试'
            ) from exc

    def data_overview(self):
        """Bounded data-level overview for the collection page's data tab."""
        levels = (
            ('stock_day', '日线 · 不复权', '日线'),
            ('stock_day_qfq', '日线 · 前复权', '日线'),
            ('stock_min', '分钟 / 小时线', '分钟 / 小时'),
            ('stock_week', '周线', '周线'),
            ('stock_month', '月线', '月线'),
            ('stock_year', '年线', '年线'),
            ('index_day', '指数日线', '指数'),
        )
        existing = set(self.db.list_collection_names())
        reference = self.db.stock_list.find_one(
            {'market': 'SH'}, {'market': 1, 'code': 1},
            sort=[('code', 1)], max_time_ms=15000)
        market_counts = {market: self.db.stock_list.count_documents(
            {'market': market}, maxTimeMS=15000) for market in ('SH', 'SZ', 'BJ')}
        raw_first = raw_last = None
        if reference and 'stock_day' in existing:
            raw_first = self.db.stock_day.find_one(
                {'market': reference['market'], 'code': reference['code']},
                {'date': 1}, sort=[('date', 1)], max_time_ms=15000)
            raw_last = self.db.stock_day.find_one(
                {'market': reference['market'], 'code': reference['code']},
                {'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        items = []
        for collection, label, level in levels:
            item = {'collection': collection, 'label': label, 'level': level,
                    'status': 'not_collected', 'documents': 0, 'securities': 0,
                    'min_date': None, 'max_date': None, 'markets': {}, 'source': 'MongoDB'}
            if collection not in existing:
                items.append(item)
                continue
            target = self.db[collection]
            try:
                item['documents'] = target.estimated_document_count()
                # A date-only sort on stock_day/stock_day_qfq is not indexed.
                # Use one reference security for daily levels; QFQ copies that
                # reference coverage unless a bounded snapshot selector exists.
                if collection in ('stock_day', 'stock_day_qfq') and reference:
                    item['min_date'] = raw_first.get('date') if raw_first else None
                    item['max_date'] = raw_last.get('date') if raw_last else None
                    item['reference_security'] = f"{reference['market']}:{reference['code']}"
                    item['coverage_method'] = 'reference_security_stock_day'
                elif collection == 'stock_week' and reference:
                    week_query = {'market': reference['market'], 'code': reference['code']}
                    first = target.find_one(week_query, {'date': 1},
                                            sort=[('date', 1)], max_time_ms=15000)
                    last = target.find_one(week_query, {'date': 1},
                                           sort=[('date', -1)], max_time_ms=15000)
                    item['min_date'] = first.get('date') if first else None
                    item['max_date'] = last.get('date') if last else None
                    item['reference_security'] = f"{reference['market']}:{reference['code']}"
                    item['coverage_method'] = 'reference_security_stock_week'
                elif collection == 'stock_min' and reference:
                    target_query = {'market': reference['market'], 'code': reference['code'],
                                    'type': '60min'}
                    first = target.find_one(target_query, {'date': 1, 'datetime': 1},
                                            sort=[('datetime', 1)], max_time_ms=15000)
                    last = target.find_one(target_query, {'date': 1, 'datetime': 1},
                                           sort=[('datetime', -1)], max_time_ms=15000)
                    item['min_date'] = first.get('date') if first else None
                    item['max_date'] = last.get('date') if last else None
                    item['reference_security'] = f"{reference['market']}:{reference['code']}"
                    item['coverage_method'] = 'reference_security_60min'
                    # 逐个周期 count_documents 在 109 万行上实测可达 119 秒（索引计数
                    # 仍要遍历全部匹配键），15 秒预算下直接抛 ExecutionTimeout，把
                    # HTTP 工作线程拖死。这里改为按索引取“已采集的周期集合”，
                    # 文档总量由 estimated_document_count 表达，不在请求路径做无界计数。
                    item['period_types'] = sorted(
                        target.distinct('type', maxTimeMS=15000) or [])
                    item['periods_source'] = 'distinct_type'
                elif collection == 'index_day':
                    first = target.find_one({}, {'date': 1}, sort=[('date', 1)], max_time_ms=15000)
                    last = target.find_one({}, {'date': 1}, sort=[('date', -1)], max_time_ms=15000)
                    item['min_date'] = first.get('date') if first else None
                    item['max_date'] = last.get('date') if last else None
                    item['coverage_method'] = 'collection_date_sort'
                if collection == 'index_day':
                    item['markets'] = {market: target.count_documents(
                        {'market': market}, maxTimeMS=15000) for market in ('SH', 'SZ', 'BJ')}
                else:
                    item['markets'] = dict(market_counts)
                if collection in ('stock_day', 'stock_day_qfq'):
                    item['securities'] = sum(market_counts.values())
                item['status'] = 'available' if item['documents'] else 'empty'
            except PyMongoError as exc:
                item['status'] = 'unavailable'
                item['error'] = type(exc).__name__
            items.append(item)
        return {'status': 'available', 'items': items,
                'generated_at': utc_now(),
                'notes': ['documents 为估算值；日线/前复权/周线日期取 stock_list 参考证券，分钟/小时线按参考证券 60min 计算',
                          '日线/前复权的市场分布与证券数来自 stock_list，不是逐文档去重',
                          'stock_min 只返回已采集的周期集合（period_types）；逐周期文档计数在百万级集合上会超时，不在请求路径计算',
                          '分钟/周/月/年线未采集时明确显示 not_collected，不回退日线']}

    def task(self, task_id):
        """Read one task by id; receipts, repair and the task handler rely on it."""
        return self._retry(lambda: self.db.market_data_tasks.find_one(
            {'_id': task_id}, max_time_ms=15000))

    def tasks(self, limit=20):
        return self._retry(lambda: list(self.db.market_data_tasks.find(
            {}, max_time_ms=15000).sort('created_at', -1).limit(limit)))

    def update(self, task_id, **fields):
        fields['updated_at'] = utc_now()
        self._retry(lambda: self.db.market_data_tasks.update_one(
            {'_id': task_id}, {'$set': fields}))

    def finish(self, task_id, status, **fields):
        if status not in TERMINAL:
            raise ValueError('Invalid terminal status.')
        fields.update(status=status, finished_at=utc_now(), updated_at=utc_now())
        self._retry(lambda: self.db.market_data_tasks.update_one(
            {'_id': task_id}, {'$set': fields, '$unset': {'active_key': ''}}))

    def cancel(self, task_id):
        self._retry(lambda: self.db.market_data_tasks.update_one(
            {'_id': task_id, 'status': {'$nin': list(TERMINAL)}},
            {'$set': {'cancel_requested': True, 'updated_at': utc_now()}}))
        return self.task(task_id)

    def cancelled(self, task_id):
        task = self._retry(lambda: self.db.market_data_tasks.find_one(
            {'_id': task_id}, {'cancel_requested': 1}, max_time_ms=15000))
        return bool(task and task.get('cancel_requested'))

    def item(self, task_id, security, **fields):
        key = {'task_id': task_id, 'market': security['market'], 'code': security['code']}
        self._retry(lambda: self.db.market_data_task_items.update_one(
            key, {'$set': dict(fields, security_id=security['security_id'],
                               updated_at=utc_now())}, upsert=True))

    def fail_running(self, task_id):
        """Mark items left running by an interrupted worker as interrupted."""
        self._retry(lambda: self.db.market_data_task_items.update_many(
            {'task_id': task_id, 'status': 'running'},
            {'$set': {'status': 'interrupted', 'error_type': 'Interrupted',
                      'error': 'collection worker stopped before this security completed',
                      'updated_at': utc_now()}}))

    def item_statuses(self, task_id):
        return self._retry(lambda: list(self.db.market_data_task_items.find(
            {'task_id': task_id}, {'_id': 0, 'security_id': 1, 'status': 1},
            max_time_ms=15000)))

    def items(self, task_id, offset=0, limit=100):
        return self._retry(lambda: list(self.db.market_data_task_items.find(
            {'task_id': task_id}, {'_id': 0}, max_time_ms=15000)
            .sort([('market', 1), ('code', 1)]).skip(offset).limit(limit)))

    def save_security(self, security, task_id):
        self._retry(lambda: self.db.stock_list.update_one(
            {'market': security['market'], 'code': security['code']},
            {'$set': dict(security, source='TDX', fetched_at=utc_now(), task_id=task_id)},
            upsert=True))

    def insert_immutable(self, collection_name, records, key_fields):
        return self._retry(lambda: self._insert_immutable(collection_name, records, key_fields))

    def _insert_immutable(self, collection_name, records, key_fields):
        """Atomic insert-if-absent, then exact hash readback. Conflicts stay visible."""
        inserted = skipped = 0
        collection = self.db[collection_name]
        for offset in range(0, len(records), 500):
            batch = records[offset:offset + 500]
            operations, keys = [], []
            for row in batch:
                key = {field: row[field] for field in key_fields}
                keys.append(key)
                operations.append(UpdateOne(key, {'$setOnInsert': row}, upsert=True))
            if not operations:
                continue
            result = collection.bulk_write(operations, ordered=False)
            inserted += result.upserted_count
            skipped += len(batch) - result.upserted_count
            actual = list(collection.find({'$or': keys}, {'_id': 0}, max_time_ms=15000))
            by_key = {tuple(row[k] for k in key_fields): row for row in actual}
            for row in batch:
                found = by_key.get(tuple(row[k] for k in key_fields))
                compared = set(row) - {'task_id', 'fetched_at', 'endpoint'}
                if found is None or any(found.get(field) != row[field] for field in compared):
                    raise TaskConflict(f'{collection_name}: conflicting/missing row; existing data retained.')
        return {'inserted': inserted, 'skipped': skipped, 'verified': len(records)}

    def replace_window(self, collection_name, records, key_fields, window, task_id):
        """Overwrite one security/window with the fetched bars.

        Rows are replaced by primary key first (so a failed readback never leaves
        the window empty), then rows from earlier runs that are no longer part of
        the source response are removed. Old snapshots in other collections are
        never touched.
        """
        def operation():
            collection = self.db[collection_name]
            for offset in range(0, len(records), 500):
                batch = records[offset:offset + 500]
                operations = [
                    ReplaceOne({field: row[field] for field in key_fields}, row, upsert=True)
                    for row in batch
                ]
                if operations:
                    collection.bulk_write(operations, ordered=False)
            stale = dict(window, task_id={'$ne': task_id})
            deleted = collection.delete_many(stale).deleted_count
            actual = list(collection.find(window, {'_id': 0}, max_time_ms=15000))
            by_key = {tuple(row[field] for field in key_fields): row for row in actual}
            compared = set()
            for row in records:
                compared.update(row)
            compared -= {'task_id', 'fetched_at', 'endpoint'}
            for row in records:
                key = tuple(row[field] for field in key_fields)
                found = by_key.get(key)
                if found is None or any(found.get(field) != row[field] for field in compared):
                    raise TaskConflict(
                        f'{collection_name}: overwrite readback mismatch; existing data retained.')
            return {'inserted': len(records), 'deleted': deleted,
                    'verified': len(actual)}
        return self._retry(operation)

    def read_period_window(self, name, security, period, start, end):
        query = {'market': security['market'], 'code': security['code'],
                 'date': {'$gte': start, '$lte': end}}
        sort_field = 'date'
        if period in ('60min', '30min', '15min', '5min', '1min'):
            query['type'] = period
            sort_field = 'datetime'
        return self._retry(lambda: list(self.db[name].find(
            query, {'_id': 0}, max_time_ms=15000).sort(sort_field, 1)))

    def read_window(self, name, security, start, end, snapshot_id=None):
        query = {'market': security['market'], 'code': security['code'],
                 'date': {'$gte': start, '$lte': end}}
        if snapshot_id:
            query['snapshot_id'] = snapshot_id
        return self._retry(lambda: list(self.db[name].find(
            query, {'_id': 0}, max_time_ms=15000).sort('date', 1)))

    def security_ids(self):
        """Explicit market:code identities written by prior successful collection."""
        rows = self._retry(lambda: list(self.db.stock_list.find(
            {'market': {'$exists': True}, 'code': {'$exists': True}},
            {'market': 1, 'code': 1}, max_time_ms=15000)))
        return sorted(f"{row['market']}:{row['code']}" for row in rows if row['market'] and row['code'])
