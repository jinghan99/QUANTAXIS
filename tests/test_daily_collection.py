"""Contract/quality tests. Fixtures are not evidence of real market coverage."""
import copy
import gzip
import json
import os
import socket
import tempfile
import struct
import threading
import unittest
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import mongomock
import psutil

from run._bootstrap import configure_backend

# Core QA imports may inspect existing indexes; this test batch is authorized.
configure_backend('dev')
from QUANTAXIS.QAFetch.tdx_daily import (
    CollectionCancelled, NoDataInWindow, SourceError, TdxDailySource, classify_security,
    normalize_actions, normalize_bars, normalize_period_bars, parse_security_list, error_details,
)
from QUANTAXIS.QASU.collection_repository import CollectionRepository, TaskConflict, digest
from QUANTAXIS.QASU.daily_collection import (
    DailyCollectionManager, Evidence, corporate_action_records, qfq_records, validate_request,
)
from QUANTAXIS.QAWebServer.collectionhandler import collection_routes
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

SECURITY = {'market': 'SZ', 'code': '000001', 'security_id': 'SZ:000001', 'protocol_market': 0, 'name': 'fixture'}
PARAMS = {'start_date': '2026-01-05', 'end_date': '2026-01-06', 'securities': ['SZ:000001'], 'mode': 'full'}


def protocol_bar(day='2026-01-05', close=10.0):
    return dict(datetime=day + ' 15:00', open=close, high=close + 1, low=close - 1, close=close, vol=100, amount=100000)


class QualityTests(unittest.TestCase):
    def test_dates_and_identity(self):
        self.assertEqual(validate_request(PARAMS, today=date(2026, 1, 9)), PARAMS)
        earlier = dict(PARAMS, start_date='2020-01-01')
        self.assertEqual(validate_request(earlier, today=date(2026, 1, 9))['start_date'], '2020-01-01')
        for changes in ({'end_date': '2027-01-01'}, {'start_date': '2026-02-30'},
                        {'start_date': '2026-01-07'}, {'start_date': '2026-1-05'},
                        {'securities': ['000001']}, {'securities': []},
                        {'securities': ['SZ:000001', 'SZ:000001']}, {'mode': 'overwrite'}, {'unexpected': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request(dict(PARAMS, **changes), today=date(2026, 1, 9))

    def test_missing_and_invalid_json_object(self):
        for payload in (None, [], 'x'):
            with self.assertRaises(ValueError):
                validate_request(payload)

    def test_period_validation_and_archive_restriction(self):
        for period in ('day', 'week', '60min', '30min', '15min', '5min', '1min'):
            with self.subTest(period=period):
                self.assertEqual(
                    validate_request(dict(PARAMS, period=period), today=date(2026, 1, 9))['period'],
                    period)
        for payload in ({'period': '2min'},
                        {'period': 'week', 'source_mode': 'tdx_archive'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_request(dict(PARAMS, **payload), today=date(2026, 1, 9))

    def test_market_classification_does_not_guess_otc(self):
        self.assertEqual(classify_security(1, '600000'), 'SH')
        self.assertEqual(classify_security(0, '300001'), 'SZ')
        self.assertEqual(classify_security(2, '920002'), 'BJ')
        self.assertIsNone(classify_security(0, '920002'))
        self.assertIsNone(classify_security(0, '830799'))
        self.assertIsNone(classify_security(1, '000001'))

    def test_raw_units_window_and_timezone(self):
        rows = normalize_bars([protocol_bar('2026-01-04'), protocol_bar('2026-01-06'), protocol_bar()],
                              SECURITY, '2026-01-05', '2026-01-06')
        self.assertEqual([r['date'] for r in rows], ['2026-01-05', '2026-01-06'])
        self.assertEqual(rows[0]['vol'], 100)
        self.assertEqual(rows[0]['amount'], 100000)
        self.assertEqual(rows[0]['date_stamp'], 1767542400.0)
        self.assertEqual(rows[0]['security_id'], 'SZ:000001')

    def test_intraday_and_week_normalization(self):
        hourly = normalize_period_bars(
            [dict(protocol_bar('2026-01-05'), datetime='2026-01-05 10:30'),
             dict(protocol_bar('2026-01-05'), datetime='2026-01-05 11:30')],
            SECURITY, '2026-01-05', '2026-01-05', '60min')
        self.assertEqual([row['datetime'] for row in hourly],
                         ['2026-01-05 10:30', '2026-01-05 11:30'])
        self.assertEqual({row['type'] for row in hourly}, {'60min'})
        self.assertTrue(all(row['security_id'] == 'SZ:000001' for row in hourly))
        weekly = normalize_period_bars(
            [protocol_bar('2026-01-02'), protocol_bar('2026-01-09')],
            SECURITY, '2026-01-01', '2026-01-31', 'week')
        self.assertEqual([row['date'] for row in weekly], ['2026-01-02', '2026-01-09'])
        self.assertEqual({row['type'] for row in weekly}, {'week'})
        with self.assertRaises(SourceError):
            normalize_period_bars(
                [dict(protocol_bar(), datetime='2026-01-05 10:30'),
                 dict(protocol_bar(), datetime='2026-01-05 10:30')],
                SECURITY, '2026-01-05', '2026-01-05', '60min')

    def test_bad_raw_rejected(self):
        for change in ({'open': 0}, {'close': float('nan')}, {'high': 8}, {'vol': -1}, {'amount': -1}):
            with self.subTest(change=change), self.assertRaises(SourceError):
                normalize_bars([dict(protocol_bar(), **change)], SECURITY, '2026-01-05', '2026-01-06')
        with self.assertRaises(SourceError):
            normalize_bars([protocol_bar(), protocol_bar()], SECURITY, '2026-01-05', '2026-01-06')
        with self.assertRaises(SourceError):
            normalize_bars([], SECURITY, '2026-01-05', '2026-01-06')

    def test_action_schema_and_confirmed_empty(self):
        self.assertEqual(normalize_actions([], SECURITY), [])
        event = dict(year=2026, month=1, day=6, category=1, fenhong=10, peigu=0, peigujia=0, songzhuangu=0)
        self.assertEqual(normalize_actions([event], SECURITY)[0]['fenhong'], 10)
        with self.assertRaises(KeyError):
            normalize_actions([{k: v for k, v in event.items() if k != 'fenhong'}], SECURITY)
        with self.assertRaises(SourceError):
            normalize_actions([dict(event, fenhong=-1)], SECURITY)

    def test_zero_volume_suspension_placeholder_is_skipped(self):
        placeholder = dict(protocol_bar('2026-01-06'),
                           vol=5.877471754111438e-39, amount=5.877471754111438e-39)
        rows = normalize_period_bars(
            [protocol_bar('2026-01-05'), placeholder], SECURITY,
            '2026-01-05', '2026-01-06', 'day')
        self.assertEqual([row['date'] for row in rows], ['2026-01-05'])
        with self.assertRaises(SourceError):
            normalize_period_bars([placeholder], SECURITY, '2026-01-06', '2026-01-06', 'day')

    def test_no_traded_bar_raises_nodatainwindow(self):
        placeholder = dict(protocol_bar('2026-01-06'),
                           vol=5.877471754111438e-39, amount=5.877471754111438e-39)
        with self.assertRaises(NoDataInWindow) as ctx:
            normalize_period_bars([placeholder], SECURITY, '2026-01-06', '2026-01-06', 'day')
        self.assertIsInstance(ctx.exception, SourceError)

    def test_corporate_action_identity_handles_duplicate_date_category(self):
        metadata = {'task_id': 't', 'source': 'TDX', 'endpoint': ['x', 1], 'fetched_at': 'f'}
        action = {'security_id': 'BJ:920222', 'market': 'BJ', 'code': '920222',
                  'date': '2022-06-10', 'category': 5, 'name': '股本变化',
                  'panqianliutong': 4049.47, 'panhouliutong': 4049.47,
                  'qianzongguben': 7110.0, 'houzongguben': 7110.0}
        other = dict(action, panqianliutong=0.0)
        legacy = digest({key: action[key] for key in ('security_id', 'date', 'category')})

        single = corporate_action_records([action], metadata)
        self.assertEqual([row['event_id'] for row in single], [legacy])

        records = corporate_action_records([action, other], metadata)
        self.assertEqual(len(records), 2)
        self.assertEqual(len({row['event_id'] for row in records}), 2)
        self.assertIn(legacy, {row['event_id'] for row in records})
        self.assertEqual({row['content_hash'] for row in records},
                         {digest(action), digest(other)})
        self.assertEqual(records, corporate_action_records([other, action], metadata))

        collapsed = corporate_action_records([action, dict(action)], metadata)
        self.assertEqual(len(collapsed), 1)
        self.assertEqual(collapsed[0]['event_id'], legacy)

        another_day = dict(action, date='2022-06-11')
        two_days = corporate_action_records([action, another_day], metadata)
        self.assertEqual(len(two_days), 2)
        self.assertTrue(all(row['event_id'] == digest(
            {key: row[key] for key in ('security_id', 'date', 'category')})
            for row in two_days))

    def test_qfq_cash_dividend_and_unadjusted_volume(self):
        bars = normalize_bars([protocol_bar(), protocol_bar('2026-01-06', 9)], SECURITY, '2026-01-05', '2026-01-06')
        actions = normalize_actions([dict(year=2026, month=1, day=6, category=1,
            fenhong=10, peigu=0, peigujia=0, songzhuangu=0)], SECURITY)
        adjusted = qfq_records(bars, actions, '2026-01-06', 'fixture')
        self.assertAlmostEqual(adjusted[0]['adj'], .9)
        self.assertAlmostEqual(adjusted[0]['close'], 9)
        self.assertEqual(adjusted[-1]['adj'], 1)
        self.assertEqual(adjusted[0]['vol'], bars[0]['vol'])
        self.assertEqual(adjusted[0]['amount'], bars[0]['amount'])
        self.assertEqual(bars[0]['close'], 10)

    def test_empty_actions_qfq_is_explicitly_identity(self):
        bars = normalize_bars([protocol_bar(), protocol_bar('2026-01-06')], SECURITY, '2026-01-05', '2026-01-06')
        self.assertTrue(all(r['adj'] == 1 for r in qfq_records(bars, [], '2026-01-06', 'fixture')))
        shifted = qfq_records(bars, [], '2026-01-07', 'fixture')
        self.assertEqual(shifted[-1]['anchor'], '2026-01-06')
        self.assertEqual(shifted[-1]['requested_end_date'], '2026-01-07')

    def test_artifacts_preserve_response_and_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = Evidence(Path(folder), 'fixture')
            evidence('fixture', {'market': 0}, response=[protocol_bar()])
            path = next(evidence.folder.glob('*.gz'))
            with gzip.open(path, 'rt', encoding='utf-8') as stream:
                self.assertEqual(json.load(stream)['response'], [protocol_bar()])
            self.assertEqual(len(json.loads((evidence.folder/'manifest.jsonl').read_text())['sha256']), 64)


class ProtocolTests(unittest.TestCase):
    def test_truncated_gbk_keeps_identity_and_original_bytes(self):
        raw_name = bytes.fromhex('baecc0fb455446c1')
        body = struct.pack('<H', 1) + struct.pack('<6sH8s4sBI4s', b'159001', 100, raw_name, b'\0'*4, 2, 0, b'\0'*4)
        row = parse_security_list(body)[0]
        self.assertEqual(row['code'], '159001')
        self.assertIsNone(row['name'])
        self.assertEqual(row['name_raw_hex'], raw_name.hex())
        self.assertEqual(row['name_decode_status'], 'unavailable_gbk')

    def test_valid_name_and_invalid_packet_boundaries(self):
        body = struct.pack('<H', 1) + struct.pack('<6sH8s4sBI4s', b'000001', 100, '平安银行'.encode('gbk'), b'\0'*4, 2, 0, b'\0'*4)
        self.assertEqual(parse_security_list(body)[0]['name'], '平安银行')
        for invalid in (b'', body[:-1], body + b'\0'):
            with self.assertRaises(SourceError):
                parse_security_list(invalid)

    def test_cleanup_error_does_not_mask_connection_error(self):
        class Socket:
            closed = False
            def close(self):
                self.closed = True
        class API:
            client = Socket()
            def connect(self, *args, **kwargs):
                raise ValueError('primary connect error')
            def disconnect(self):
                raise RuntimeError('secondary close error')
        api = API()
        source = TdxDailySource(lambda *a, **k: None, lambda: False, [('fixture', 7709)])
        with patch('QUANTAXIS.QAFetch.tdx_daily.EvidenceTdxAPI', return_value=api):
            with self.assertRaisesRegex(ValueError, 'primary connect error'):
                with source.connection(('fixture', 7709)):
                    pass
        self.assertIsNone(api.client)

    def test_underlying_protocol_exception_is_retained(self):
        error = RuntimeError('wrapper')
        error.original_exception = UnicodeDecodeError('gbk', b'\xc1', 0, 1, 'incomplete multibyte sequence')
        self.assertEqual(error_details(error)['original_type'], 'UnicodeDecodeError')

    def source(self, api, cancelled=lambda: False):
        class FixtureSource(TdxDailySource):
            @contextmanager
            def connection(self, endpoint):
                self.check_cancelled()
                yield api
        return FixtureSource(lambda *a, **k: None, cancelled, [('fixture', 7709)])

    def test_daily_pagination_is_bounded_and_filters_window(self):
        class API:
            ip, port = 'fixture', 7709
            offsets = []
            def get_security_bars(self, category, market, code, offset, count):
                self.offsets.append(offset)
                n = 800 if offset == 0 else 2
                return [protocol_bar((date(2026, 1, 6) - timedelta(days=offset+i)).isoformat()) for i in range(n)]
            def get_xdxr_info(self, *args):
                return []
        api = API()
        bars, actions, _ = self.source(api).fetch(SECURITY, '2023-01-01', '2026-01-06')
        self.assertEqual(api.offsets, [0, 800])
        self.assertEqual(len(bars), 802)
        self.assertEqual(actions, [])

    def test_hourly_fetch_uses_category_three_and_skips_actions(self):
        class API:
            ip, port = 'fixture', 7709
            categories = []
            def get_security_bars(self, category, market, code, offset, count):
                self.categories.append(category)
                return [dict(protocol_bar('2026-01-05'), datetime='2026-01-05 10:30')]
            def get_xdxr_info(self, *args):
                raise AssertionError('intraday must not request corporate actions')
        api = API()
        bars, actions, _, coverage = self.source(api).fetch_period(
            SECURITY, '2026-01-05', '2026-01-05', '60min')
        self.assertEqual(api.categories, [3])
        self.assertEqual(len(bars), 1)
        self.assertEqual(actions, [])
        self.assertEqual(coverage, 'full')

    def test_missing_response_does_not_become_no_actions(self):
        class API:
            ip, port = 'fixture', 7709
            def get_security_bars(self, *args):
                return [protocol_bar()]
            def get_xdxr_info(self, *args):
                return None
        with self.assertRaises(SourceError):
            self.source(API()).fetch(SECURITY, '2026-01-05', '2026-01-06')

    def test_cancel_before_protocol_call(self):
        with self.assertRaises(CollectionCancelled):
            self.source(None, lambda: True).fetch(SECURITY, '2026-01-05', '2026-01-06')


class MemoryRepository:
    """Lifecycle fixture only; real persistence is verified separately through HTTP."""
    def __init__(self):
        self.records, self.item_records = {}, {}
        self.market_writes = 0
    def create(self, task):
        if any(t['status'] not in ('partial', 'failed', 'cancelled', 'unsupported', 'interrupted', 'completed') for t in self.records.values()):
            raise TaskConflict('active')
        self.records[task['task_id']] = copy.deepcopy(task)
    def task(self, key):
        return copy.deepcopy(self.records.get(key))
    def update(self, key, **fields):
        self.records[key].update(fields)
    def finish(self, key, status, **fields):
        self.update(key, status=status, **fields)
    def cancelled(self, key):
        return self.records[key]['cancel_requested']
    def cancel(self, key):
        if key in self.records:
            self.update(key, cancel_requested=True)
        return self.task(key)
    def item(self, key, security, **fields):
        self.item_records.setdefault((key, security['security_id']), {}).update(fields)
    def data_overview(self):
        return {'status': 'available', 'generated_at': 'fixture',
                'items': [{'collection': 'stock_day', 'label': '日线 · 不复权',
                           'level': '日线', 'status': 'available', 'documents': 2,
                           'securities': 1, 'min_date': '2026-01-05',
                           'max_date': '2026-01-06', 'markets': {'SH': 0, 'SZ': 2, 'BJ': 0},
                           'source': 'fixture'}],
                'notes': ['fixture']}


class CoverageSource:
    def __init__(self, record, cancelled):
        self.cancelled = cancelled
    def check_cancelled(self):
        if self.cancelled():
            raise CollectionCancelled()
    def universe(self):
        self.check_cancelled()
        return [SECURITY], dict(market_counts={'SH': 0, 'SZ': 1, 'BJ': 0}, historical_membership='unsupported', calendar_coverage='unverified')
    def fetch(self, *args):
        raise SourceError('fixture source unavailable')


class LifecycleTests(unittest.TestCase):
    def test_full_market_gate_has_no_market_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = MemoryRepository()
            manager = DailyCollectionManager(repo, Path(folder), source_factory=CoverageSource)
            try:
                task = manager.submit(dict(PARAMS, securities=None))
                manager.worker.submit(lambda: None).result(3)
                actual = repo.task(task['task_id'])
                self.assertEqual(actual['status'], 'unsupported')
                self.assertEqual(actual['market_data_writes'], 0)
                self.assertEqual(len(actual['reasons']), 3)
                self.assertTrue((Path(folder)/task['task_id']/'receipt.json').is_file())
            finally:
                manager.close()

    def test_zero_success_is_failed_and_parent_resume_retains_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = MemoryRepository()
            manager = DailyCollectionManager(repo, Path(folder), source_factory=CoverageSource)
            try:
                task = manager.submit(PARAMS)
                manager.worker.submit(lambda: None).result(3)
                self.assertEqual(repo.task(task['task_id'])['status'], 'failed')
                child = manager.submit({'resume_from': task['task_id']})
                manager.worker.submit(lambda: None).result(3)
                self.assertEqual(child['resume_from'], task['task_id'])
                self.assertEqual(len(repo.records), 2)
                self.assertNotEqual(child['task_id'], task['task_id'])
            finally:
                manager.close()


class HTTPContractTests(AsyncHTTPTestCase):
    def get_app(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = MemoryRepository()
        self.manager = DailyCollectionManager(self.repo, Path(self.folder.name), source_factory=CoverageSource)
        return Application(collection_routes(self.manager))
    def tearDown(self):
        self.manager.close()
        self.folder.cleanup()
        super().tearDown()
    def test_invalid_body_and_identity_return_400(self):
        for body in ('{', json.dumps(dict(PARAMS, securities=['000001']))):
            result = self.fetch('/data/collection/tasks', method='POST', body=body)
            self.assertEqual(result.code, 400)
            self.assertEqual(json.loads(result.body)['status'], 'failed')
    def test_task_submission_and_not_found(self):
        result = self.fetch('/data/collection/tasks', method='POST', body=json.dumps(dict(PARAMS, securities=None)))
        self.assertEqual(result.code, 202)
        task_id = json.loads(result.body)['task_id']
        self.assertEqual(self.fetch('/data/collection/tasks/' + task_id).code, 200)
        self.assertEqual(self.fetch('/data/collection/tasks/' + '0'*32).code, 404)
        self.assertEqual(self.fetch('/data/collection/tasks/' + task_id + '/cancel').code, 405)
    def test_data_overview_has_explicit_levels(self):
        result = self.fetch('/data/collection/overview')
        self.assertEqual(result.code, 200)
        body = json.loads(result.body)
        self.assertEqual(body['status'], 'available')
        self.assertEqual(body['items'][0]['collection'], 'stock_day')
        self.assertEqual(body['items'][0]['documents'], 2)

    def test_item_pagination_rejects_unbounded_limit(self):
        result = self.fetch('/data/collection/tasks', method='POST', body=json.dumps(dict(PARAMS, securities=None)))
        task_id = json.loads(result.body)['task_id']
        self.assertEqual(self.fetch('/data/collection/tasks/' + task_id + '/items?limit=999999').code, 400)


class OrphanRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.database = mongomock.MongoClient().quantaxis
        self.repository = CollectionRepository(self.database)
        self.folder = tempfile.mkdtemp(prefix='qa-recovery-')

    def _task(self, task_id, pid, started, status='running', created_at=None):
        # 孤儿回收只处理 48 小时内的任务；fixture 必须相对当前时间，
        # 固定日期会让该用例随时间推移必然失败（2026-12-11 已发生）。
        if created_at is None:
            from datetime import datetime, timedelta, timezone
            created_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        self.database.market_data_tasks.insert_one({
            '_id': task_id, 'task_id': task_id, 'environment': 'dev',
            'status': status, 'phase': 'download', 'owner_host': socket.gethostname(),
            'owner_pid': pid, 'owner_process_started': started,
            'active_key': 'stock_collection_day', 'created_at': created_at,
            'parameters': {'period': 'day', 'start_date': '2026-11-09',
                           'end_date': '2026-11-09', 'securities': [SECURITY['security_id']],
                           'mode': 'incremental'},
        })
        self.database.market_data_task_items.insert_one({
            'task_id': task_id, 'market': SECURITY['market'], 'code': SECURITY['code'],
            'security_id': SECURITY['security_id'], 'status': 'running'})

    def test_dead_owner_is_interrupted_and_active_key_is_freed(self):
        task_id = 'a' * 32
        self._task(task_id, 999999, 1.0)
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev')
        try:
            result = manager.recover_orphans()
        finally:
            manager.close()
        self.assertIn(task_id, result['recovered'])
        task = self.repository.task(task_id)
        self.assertEqual(task['status'], 'interrupted')
        self.assertNotIn('active_key', task)
        item = self.database.market_data_task_items.find_one(
            {'task_id': task_id, 'security_id': SECURITY['security_id']})
        self.assertEqual(item['status'], 'interrupted')

    def test_live_owner_is_left_running(self):
        task_id = 'b' * 32
        self._task(task_id, os.getpid(), psutil.Process().create_time())
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev')
        try:
            result = manager.recover_orphans()
        finally:
            manager.close()
        self.assertNotIn(task_id, result['recovered'])
        self.assertEqual(self.repository.task(task_id)['status'], 'running')

    def test_recent_orphan_is_auto_repaired(self):
        task_id = 'c' * 32
        self._task(task_id, 999999, 1.0)
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev')
        child = {'task_id': 'd' * 32}
        try:
            with patch.object(manager, 'repair', return_value=child) as repair:
                result = manager.recover_orphans(auto_repair=True)
        finally:
            manager.close()
        repair.assert_called_once_with(task_id)
        self.assertEqual(result['repairs'], [{'parent': task_id, 'child': child['task_id']}])

    def test_stale_orphan_is_not_auto_repaired(self):
        task_id = 'f' * 32
        self._task(task_id, 999999, 1.0,
                   created_at='2026-01-01T00:00:00+00:00')
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev')
        try:
            with patch.object(manager, 'repair', return_value={'task_id': 'g' * 32}) as repair:
                result = manager.recover_orphans(auto_repair=True)
        finally:
            manager.close()
        repair.assert_not_called()
        self.assertEqual(result['repairs'], [])

    def test_repair_uses_full_overwrite_for_incomplete_securities(self):
        task_id = 'e' * 32
        self._task(task_id, 999999, 1.0)
        self.repository.finish(task_id, 'interrupted')
        self.database.market_data_task_items.update_one(
            {'task_id': task_id, 'security_id': SECURITY['security_id']},
            {'$set': {'status': 'failed'}})
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev')
        try:
            with patch.object(manager, 'submit', return_value={'task_id': 'f' * 32}) as submit:
                manager.repair(task_id)
        finally:
            manager.close()
        payload = submit.call_args.args[0]
        self.assertEqual(payload['mode'], 'full')
        self.assertEqual(payload['securities'], [SECURITY['security_id']])


class IncrementalReconciliationTests(unittest.TestCase):
    """A stored row that differs from the source must not leave the security stale."""

    class Repository(CollectionRepository):
        """Mongomock-compatible bulk operations; same conflict semantics as production."""

        def insert_immutable(self, collection_name, records, key_fields):
            collection = self.db[collection_name]
            inserted = skipped = 0
            for row in records:
                key = {field: row[field] for field in key_fields}
                found = collection.find_one(key)
                if found is None:
                    collection.insert_one(dict(row))
                    inserted += 1
                    continue
                compared = set(row) - {'task_id', 'fetched_at', 'endpoint'}
                if any(found.get(field) != row[field] for field in compared):
                    raise TaskConflict(f'{collection_name}: conflicting/missing row; existing data retained.')
                skipped += 1
            return {'inserted': inserted, 'skipped': skipped, 'verified': len(records)}

        def replace_window(self, collection_name, records, key_fields, window, task_id):
            collection = self.db[collection_name]
            collection.delete_many(window)
            if records:
                collection.insert_many([dict(row) for row in records])
            actual = list(collection.find(window))
            by_key = {tuple(row[field] for field in key_fields): row for row in actual}
            for row in records:
                found = by_key.get(tuple(row[field] for field in key_fields))
                compared = set(row) - {'task_id', 'fetched_at', 'endpoint'}
                if found is None or any(found.get(field) != row[field] for field in compared):
                    raise TaskConflict('overwrite readback mismatch; existing data retained.')
            return {'inserted': len(records), 'deleted': 0, 'verified': len(actual)}

    def setUp(self):
        self.database = mongomock.MongoClient().quantaxis
        self.repository = self.Repository(self.database)
        self.folder = tempfile.mkdtemp(prefix='qa-reconcile-')

    def test_explicit_unsupported_identity_is_reported_and_others_collected(self):
        manager = DailyCollectionManager(
            self.repository, Path(self.folder), 'dev', source_factory=self._source)
        try:
            task = manager.submit(dict(
                PARAMS, securities=[SECURITY['security_id'], 'SH:513100']))
            manager.worker.submit(lambda: None).result(5)
            actual = self.repository.task(task['task_id'])
            self.assertNotEqual(actual['status'], 'unsupported')
            self.assertEqual(actual['succeeded'], 1)
            self.assertEqual(actual['unavailable_scope_count'], 1)
            self.assertIn('SH:513100', actual['unavailable_scope'])
        finally:
            manager.close()

    def _no_data_source(self, record, cancelled):
        class Source:
            def check_cancelled(self):
                if cancelled():
                    raise CollectionCancelled()
            def universe(self):
                return [SECURITY], dict(market_counts={'SH': 0, 'SZ': 1, 'BJ': 0},
                                        historical_membership='unsupported',
                                        calendar_coverage='unverified')
            def fetch_period(self, security, start, end, period):
                raise NoDataInWindow(
                    'No day bars in requested window after excluding 1 zero-volume '
                    'suspension placeholder(s); listing/suspension not inferred.')
        return Source()

    def test_no_data_in_window_is_unavailable_and_not_repaired(self):
        manager = DailyCollectionManager(
            self.repository, Path(self.folder), 'dev', source_factory=self._no_data_source)
        try:
            task = manager.submit(PARAMS)
            manager.worker.submit(lambda: None).result(5)
            actual = self.repository.task(task['task_id'])
            self.assertEqual(actual['failed'], 0)
            self.assertEqual(actual['unavailable'], 1)
            self.assertIn('no traded bars', ' '.join(actual['reasons']))
            statuses = self.repository.item_statuses(task['task_id'])
            item = [row for row in statuses if row['security_id'] == SECURITY['security_id']]
            self.assertEqual(len(item), 1)
            self.assertEqual(item[0]['status'], 'unavailable')
            # A deterministic no-data window must not be re-queued for repair.
            with self.assertRaises(TaskConflict):
                manager.repair(task['task_id'])
        finally:
            manager.close()

    def _source(self, record, cancelled):
        class Source:
            def __init__(self):
                pass
            def check_cancelled(self):
                if cancelled():
                    raise CollectionCancelled()
            def universe(self):
                return [SECURITY], dict(market_counts={'SH': 0, 'SZ': 1, 'BJ': 0},
                                        historical_membership='unsupported',
                                        calendar_coverage='unverified')
            def fetch_period(self, security, start, end, period):
                rows = [protocol_bar('2026-01-05', close=11.0),
                        protocol_bar('2026-01-06', close=12.0)]
                return normalize_period_bars(rows, security, start, end, period), [], ['fixture', 7709], 'full'
        return Source()

    def test_conflicting_stored_row_is_reconciled_in_the_same_run(self):
        self.database.stock_day.insert_one({
            'market': 'SZ', 'code': '000001', 'security_id': 'SZ:000001',
            'date': '2026-01-05', 'open': 9.99, 'high': 9.99, 'low': 9.99,
            'close': 9.99, 'vol': 1.0, 'amount': 1.0, 'adjustment': 'raw',
            'content_hash': 'stale', 'date_stamp': 0.0,
            'task_id': 'stale', 'fetched_at': '2026-01-01T00:00:00+00:00',
            'units': {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'}})
        manager = DailyCollectionManager(self.repository, Path(self.folder), 'dev',
                                         source_factory=self._source)
        try:
            task = manager.submit(dict(PARAMS, mode='incremental'))
            manager.worker.submit(lambda: None).result(30)
        finally:
            manager.close()
        finished = self.repository.task(task['task_id'])
        self.assertEqual(finished['status'], 'partial', finished.get('reasons'))
        self.assertEqual((finished['succeeded'], finished['failed']), (1, 0))
        item = self.database.market_data_task_items.find_one(
            {'task_id': task['task_id'], 'security_id': 'SZ:000001'})
        self.assertIsNotNone(item['reconciled'])
        self.assertEqual(item['status'], 'completed')
        stored = {row['date']: row for row in self.database.stock_day.find(
            {'market': 'SZ', 'code': '000001'})}
        self.assertEqual(stored['2026-01-05']['close'], 11.0)
        self.assertEqual(stored['2026-01-06']['close'], 12.0)
        self.assertTrue(any('window was replaced' in reason for reason in finished['reasons']))


class CancelQueuedTests(unittest.TestCase):
    def test_cancel_queued_task_releases_active_key_immediately(self):
        database = mongomock.MongoClient().quantaxis
        repository = CollectionRepository(database)
        folder = tempfile.mkdtemp(prefix='qa-cancel-')
        task_id = 'f' * 32
        database.market_data_tasks.insert_one({
            '_id': task_id, 'task_id': task_id, 'environment': 'dev',
            'status': 'queued', 'phase': 'queued',
            'owner_host': socket.gethostname(), 'owner_pid': os.getpid(),
            'owner_process_started': psutil.Process().create_time(),
            'active_key': 'stock_collection_day', 'cancel_requested': False,
            'parameters': {'period': 'day'}})
        manager = DailyCollectionManager(repository, Path(folder), 'dev')
        try:
            result = manager.cancel(task_id)
        finally:
            manager.close()
        self.assertEqual(result['status'], 'cancelled')
        self.assertNotIn('active_key', result)
        self.assertIsNone(database.market_data_tasks.find_one({'active_key': 'stock_collection_day'}))


if __name__ == '__main__':
    unittest.main()
