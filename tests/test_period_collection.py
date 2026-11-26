"""Period-collection contracts that do not require a live MongoDB.

Modules are loaded by path so importing this test never triggers QUANTAXIS
import-time index creation. Repository persistence is exercised with a small
in-memory collection that implements only the operations used by the collector.
"""
import copy
import importlib.util
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SECURITY = {'market': 'SZ', 'code': '000001', 'security_id': 'SZ:000001',
            'protocol_market': 0, 'name': 'fixture'}


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ModuleFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tdx = load('period_tdx_under_test', 'QUANTAXIS/QAFetch/tdx_daily.py')
        cls.repository = load('period_repository_under_test',
                              'QUANTAXIS/QASU/collection_repository.py')
        for package in ('QUANTAXIS', 'QUANTAXIS.QAFetch', 'QUANTAXIS.QASU'):
            sys.modules.setdefault(package, types.ModuleType(package))
        sys.modules['QUANTAXIS.QAFetch.tdx_daily'] = cls.tdx
        sys.modules['QUANTAXIS.QASU.collection_repository'] = cls.repository
        cls.collection = load('period_collection_under_test',
                              'QUANTAXIS/QASU/daily_collection.py')


def protocol_bar(datetime='2026-01-05 10:30', close=10.0):
    return {'datetime': datetime, 'open': close, 'high': close + 1,
            'low': close - 1, 'close': close, 'vol': 100, 'amount': 100000}


SHANGHAI = ZoneInfo('Asia/Shanghai')


class IntradayCompletionTests(ModuleFixture):
    def test_forming_bar_is_not_persisted(self):
        now = datetime(2026, 1, 5, 10, 45, tzinfo=SHANGHAI)
        bars = self.tdx.normalize_period_bars(
            [protocol_bar('2026-01-05 10:30'), protocol_bar('2026-01-05 11:30')],
            SECURITY, '2026-01-05', '2026-01-05', '60min', now=now)
        self.assertEqual([bar['datetime'] for bar in bars], ['2026-01-05 10:30'])

    def test_only_forming_bars_is_an_explicit_error(self):
        now = datetime(2026, 1, 5, 10, 15, tzinfo=SHANGHAI)
        with self.assertRaisesRegex(self.tdx.SourceError, 'still forming'):
            self.tdx.normalize_period_bars(
                [protocol_bar('2026-01-05 10:30')],
                SECURITY, '2026-01-05', '2026-01-05', '60min', now=now)


class NormalizationTests(ModuleFixture):
    def test_hourly_rows_keep_datetime_and_type(self):
        rows = [protocol_bar('2026-01-05 10:30'), protocol_bar('2026-01-05 11:30')]
        bars = self.tdx.normalize_period_bars(rows, SECURITY, '2026-01-05', '2026-01-05', '60min')
        self.assertEqual([bar['datetime'] for bar in bars],
                         ['2026-01-05 10:30', '2026-01-05 11:30'])
        self.assertEqual({bar['type'] for bar in bars}, {'60min'})
        self.assertTrue(all(bar['date'] == '2026-01-05' for bar in bars))

    def test_week_rows_use_week_ending_date(self):
        bars = self.tdx.normalize_period_bars(
            [protocol_bar('2026-01-02 15:00'), protocol_bar('2026-01-09 15:00')],
            SECURITY, '2026-01-01', '2026-01-31', 'week')
        self.assertEqual([bar['date'] for bar in bars], ['2026-01-02', '2026-01-09'])
        self.assertEqual({bar['type'] for bar in bars}, {'week'})

    def test_duplicate_intraday_minute_is_rejected(self):
        with self.assertRaises(self.tdx.SourceError):
            self.tdx.normalize_period_bars(
                [protocol_bar('2026-01-05 10:30'), protocol_bar('2026-01-05 10:30')],
                SECURITY, '2026-01-05', '2026-01-05', '60min')


class FetchPeriodTests(ModuleFixture):
    def test_hourly_fetch_uses_category_three_and_skips_actions(self):
        class API:
            ip, port = 'fixture', 7709
            categories = []

            def get_security_bars(self, category, market, code, offset, count):
                self.categories.append(category)
                return [protocol_bar('2026-01-05 10:30')]

            def get_xdxr_info(self, *args):
                raise AssertionError('intraday must not request corporate actions')

        class FixtureSource(self.tdx.TdxDailySource):
            def __init__(self, api):
                super().__init__(lambda *args, **kwargs: None, lambda: False, [('fixture', 7709)])
                self.api = api

            def connection(self, endpoint):
                class Manager:
                    def __enter__(self_inner):
                        return self.api

                    def __exit__(self_inner, *exc):
                        return False
                return Manager()

        api = API()
        bars, actions, _, coverage = FixtureSource(api).fetch_period(
            SECURITY, '2026-01-05', '2026-01-05', '60min')
        self.assertEqual(api.categories, [3])
        self.assertEqual(len(bars), 1)
        self.assertEqual(actions, [])
        self.assertEqual(coverage, 'full')


class AllScopeResolutionTests(ModuleFixture):
    def test_delisted_identities_are_reported_not_aborting(self):
        available, missing = self.collection.resolve_all_scope(
            ['SH:600000', 'SH:600068', 'SZ:000001', 'SH:600000'],
            ['SH:600000', 'SZ:000001'])
        self.assertEqual(available, ['SH:600000', 'SZ:000001'])
        self.assertEqual(missing, ['SH:600068'])

    def test_no_intersection_is_explicit(self):
        available, missing = self.collection.resolve_all_scope(
            ['SH:600068'], ['SH:600000'])
        self.assertEqual(available, [])
        self.assertEqual(missing, ['SH:600068'])


class RequestTests(ModuleFixture):
    PARAMS = {'start_date': '2026-01-05', 'end_date': '2026-01-06',
              'securities': ['SZ:000001'], 'mode': 'full'}

    def test_all_periods_are_accepted(self):
        for period in ('day', 'week', '60min', '30min', '15min', '5min', '1min'):
            with self.subTest(period=period):
                result = self.collection.validate_request(
                    dict(self.PARAMS, period=period), today=date(2026, 1, 9))
                self.assertEqual(result['period'], period)

    def test_invalid_period_and_archive_mismatch_are_rejected(self):
        for payload in ({'period': '2min'},
                        {'period': 'week', 'source_mode': 'tdx_archive'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.collection.validate_request(
                    dict(self.PARAMS, **payload), today=date(2026, 1, 9))

    def test_intraday_today_is_allowed_before_daily_close(self):
        before_close = datetime(2026, 11, 6, 11, 0, tzinfo=SHANGHAI)
        payload = {'start_date': '2026-11-01', 'end_date': '2026-11-06',
                   'mode': 'incremental', 'period': '60min', 'scope': 'all'}
        result = self.collection.validate_request(payload, now=before_close)
        self.assertEqual(result['end_date'], '2026-11-06')

    def test_daily_today_is_still_rejected_before_close(self):
        before_close = datetime(2026, 11, 6, 11, 0, tzinfo=SHANGHAI)
        payload = {'start_date': '2026-11-01', 'end_date': '2026-11-06',
                   'mode': 'incremental', 'period': 'day', 'scope': 'all'}
        with self.assertRaisesRegex(ValueError, 'latest potentially closed day'):
            self.collection.validate_request(payload, now=before_close)

    def test_all_scope_is_resolved_server_side(self):
        payload = {'start_date': '2026-01-05', 'end_date': '2026-01-06',
                   'mode': 'incremental', 'scope': 'all'}
        result = self.collection.validate_request(payload, today=date(2026, 1, 9))
        self.assertEqual(result['scope'], 'all')
        self.assertIsNone(result['securities'])
        self.assertNotIn('securities', payload)

    def test_all_scope_rejects_client_supplied_universe(self):
        with self.assertRaises(ValueError):
            self.collection.validate_request(
                dict(self.PARAMS, scope='all'), today=date(2026, 1, 9))

    def test_specified_scope_requires_a_list(self):
        with self.assertRaises(ValueError):
            self.collection.validate_request(
                {'start_date': '2026-01-05', 'end_date': '2026-01-06',
                 'mode': 'incremental', 'scope': 'specified'},
                today=date(2026, 1, 9))

    def test_legacy_payload_shape_is_unchanged(self):
        self.assertEqual(
            self.collection.validate_request(self.PARAMS, today=date(2026, 1, 9)),
            self.PARAMS)

    def test_period_storage_contract(self):
        self.assertEqual(self.collection.PERIOD_STORAGE['day'][0], 'stock_day')
        self.assertEqual(self.collection.PERIOD_STORAGE['week'][0], 'stock_week')
        self.assertEqual(self.collection.PERIOD_STORAGE['60min'][0], 'stock_min')
        self.assertEqual(self.collection.PERIOD_STORAGE['60min'][1],
                         ['market', 'code', 'type', 'datetime'])
        self.assertNotEqual(self.collection.PERIOD_STORAGE['60min'][0],
                            self.collection.PERIOD_STORAGE['week'][0])


def matches(document, query):
    for key, condition in query.items():
        if isinstance(condition, dict):
            value = document.get(key)
            if '$gte' in condition and (value is None or value < condition['$gte']):
                return False
            if '$lte' in condition and (value is None or value > condition['$lte']):
                return False
            if '$ne' in condition and document.get(key) == condition['$ne']:
                return False
        elif document.get(key) != condition:
            return False
    return True


class FakeCursor(list):
    def sort(self, *args, **kwargs):
        return self


class FakeResult:
    def __init__(self, upserted=0):
        self.upserted_count = upserted


class FakeCollection:
    def __init__(self):
        self.documents = []

    def bulk_write(self, operations, ordered=False):
        upserted = 0
        for operation in operations:
            existing = next((row for row in self.documents
                             if matches(row, operation._filter)), None)
            if existing is None:
                self.documents.append(copy.deepcopy(operation._doc))
                upserted += 1
            else:
                existing.clear()
                existing.update(copy.deepcopy(operation._doc))
        return FakeResult(upserted)

    def delete_many(self, query):
        before = len(self.documents)
        self.documents = [row for row in self.documents if not matches(row, query)]

        class Result:
            deleted_count = before - len(self.documents)
        return Result()

    def find(self, query, projection=None, **kwargs):
        return FakeCursor(copy.deepcopy(row) for row in self.documents
                          if matches(row, query))

    def find_one(self, query, **kwargs):
        for row in self.documents:
            if matches(row, query):
                return copy.deepcopy(row)
        return None


class FakeDatabase:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self[name]


class RepositoryOverwriteTests(ModuleFixture):
    WINDOW = {'market': 'SZ', 'code': '000001', 'type': '60min',
              'date': {'$gte': '2026-01-05', '$lte': '2026-01-05'}}

    @staticmethod
    def record(datetime, task='t1', close=10.0):
        return {'market': 'SZ', 'code': '000001', 'type': '60min',
                'datetime': datetime, 'date': datetime[:10], 'close': close,
                'task_id': task, 'source': 'TDX', 'content_hash': 'h-' + datetime,
                'fetched_at': task, 'endpoint': ['fixture', 7709]}

    def test_repository_reads_one_task_by_id(self):
        database = FakeDatabase()
        database['market_data_tasks'].documents.append(
            {'_id': 'task-1', 'status': 'queued'})
        repository = self.repository.CollectionRepository(database)
        self.assertEqual(repository.task('task-1')['status'], 'queued')
        self.assertIsNone(repository.task('missing'))

    def test_overwrite_replaces_and_removes_stale_rows(self):
        database = FakeDatabase()
        repository = self.repository.CollectionRepository(database)
        repository.replace_window(
            'stock_min',
            [self.record('2026-01-05 10:30'), self.record('2026-01-05 11:30')],
            ['market', 'code', 'type', 'datetime'], self.WINDOW, 't1')
        rows = repository.read_period_window(
            'stock_min', {'market': 'SZ', 'code': '000001'}, '60min',
            '2026-01-05', '2026-01-05')
        self.assertEqual(len(rows), 2)
        repository.replace_window(
            'stock_min', [self.record('2026-01-05 10:30', task='t2', close=10.5)],
            ['market', 'code', 'type', 'datetime'], self.WINDOW, 't2')
        rows = repository.read_period_window(
            'stock_min', {'market': 'SZ', 'code': '000001'}, '60min',
            '2026-01-05', '2026-01-05')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['close'], 10.5)
        self.assertEqual(rows[0]['task_id'], 't2')


if __name__ == '__main__':
    unittest.main()
