"""Bounded RAW daily downloads from the existing TDX protocol, with evidence."""
from __future__ import annotations

import math
import hashlib
import io
import struct
import sys
import threading
import time as _time
import zipfile
from contextlib import contextmanager
from datetime import datetime, time
from typing import Callable
from zoneinfo import ZoneInfo

from pytdx.hq import TdxHq_API
from pytdx.helper import get_volume
from pytdx.parser.get_security_list import GetSecurityList

SOURCE = 'TDX'
SHANGHAI = ZoneInfo('Asia/Shanghai')

# TDX protocol K-line categories used by this collector. ``day`` stays the
# default so existing callers and the QFQ snapshot contract are unchanged.
PERIODS = {
    'day': {'category': 9, 'type': 'day', 'granularity': 'date'},
    'week': {'category': 5, 'type': 'week', 'granularity': 'date'},
    '60min': {'category': 3, 'type': '60min', 'granularity': 'datetime'},
    '30min': {'category': 2, 'type': '30min', 'granularity': 'datetime'},
    '15min': {'category': 1, 'type': '15min', 'granularity': 'datetime'},
    '5min': {'category': 0, 'type': '5min', 'granularity': 'datetime'},
    '1min': {'category': 8, 'type': '1min', 'granularity': 'datetime'},
}

# TDX emits a stranded float (5.877e-39, i.e. half of float32's smallest
# normal value) for suspended securities instead of omitting the bar. It is a
# zero-volume placeholder, not a traded bar; it must not be stored as real data.
ZERO_VOLUME_EPSILON = 1e-30


class SourceError(RuntimeError):
    """A response was absent, incomplete or inconsistent."""


class NoDataInWindow(SourceError):
    """The security has no traded bar in the requested window (suspension/halt/new listing)."""


class CollectionCancelled(RuntimeError):
    """Cancellation was observed at a bounded operation boundary."""


def error_details(exc):
    original = getattr(exc, 'original_exception', None)
    return {'type': type(exc).__name__, 'message': str(exc),
            'original_type': type(original).__name__ if original else None,
            'original_message': repr(original) if original else None}


def parse_security_list(body):
    """Keep undecodable names missing and preserve their exact eight bytes."""
    if len(body) < 2:
        raise SourceError('Truncated security-list header.')
    count = struct.unpack_from('<H', body)[0]
    if len(body) != 2 + count * 29:
        raise SourceError('Security-list packet length does not match its count.')
    result = []
    for index in range(count):
        code, unit, name_bytes, _, decimals, previous, _ = struct.unpack_from('<6sH8s4sBI4s', body, 2 + index * 29)
        code = code.decode('ascii')
        if len(code) != 6 or not code.isdigit():
            raise SourceError('Invalid security code bytes.')
        try:
            name = name_bytes.decode('gbk').rstrip('\x00')
            status = 'decoded'
        except UnicodeDecodeError:
            name, status = None, 'unavailable_gbk'
        result.append(dict(code=code, volunit=unit, name=name, name_decode_status=status,
                           name_raw_hex=name_bytes.hex(), decimal_point=decimals, pre_close=get_volume(previous)))
    return result


class EvidenceSecurityList(GetSecurityList):
    def parseResponse(self, body_buf):
        self.record('security_list_packet', self.parameters, response={'body_hex': body_buf.hex()})
        return parse_security_list(body_buf)


class EvidenceTdxAPI(TdxHq_API):
    """Local protocol adapter; installed pytdx and its global classes are untouched."""
    def __init__(self, record):
        super().__init__(raise_exception=True, auto_retry=False)
        self.record = record

    def get_security_list(self, market, start):
        parser = EvidenceSecurityList(self.client, lock=self.lock)
        parser.record = self.record
        parser.parameters = {'args': [market, start], 'endpoint': [self.ip, self.port]}
        parser.setParams(market, start)
        return parser.call_api()


def classify_security(protocol_market: int, code: str) -> str | None:
    if protocol_market == 1 and code.startswith(('60', '68')):
        return 'SH'
    if protocol_market == 0 and code.startswith(('00', '30')):
        return 'SZ'
    # Old 4/8 prefixes include NEEQ securities and are deliberately not guessed.
    if code.startswith('920') and protocol_market == 2:
        return 'BJ'
    return None


def normalize_bars(rows: list[dict], security: dict, start: str, end: str) -> list[dict]:
    """Daily RAW bars (kept as the stable public helper used by callers/tests)."""
    return normalize_period_bars(rows, security, start, end, 'day')


def normalize_period_bars(rows: list[dict], security: dict, start: str, end: str,
                          period: str = 'day', now: datetime | None = None) -> list[dict]:
    """Validate RAW bars for one TDX period and attach explicit time fields.

    Daily keeps its original document shape so incremental readback remains
    compatible. Intraday rows store both the bar datetime and its trading date;
    weekly rows use the week-ending date and ``type='week'``.

    For intraday periods a bar is kept only when its labelled end time is not
    later than ``now`` (Asia/Shanghai). This lets a request ending today include
    today's already-closed hourly/minute bars without persisting the bar that is
    still forming.
    """
    if period not in PERIODS:
        raise SourceError('Unsupported period: ' + str(period))
    spec = PERIODS[period]
    intraday = spec['granularity'] == 'datetime'
    current = now or datetime.now(SHANGHAI)
    result, seen, skipped_forming, skipped_suspended = [], set(), 0, 0
    for row in rows:
        raw = str(row['datetime'])
        day = raw[:10]
        datetime.strptime(day, '%Y-%m-%d')
        if not start <= day <= end:
            continue
        if intraday:
            try:
                parsed = datetime.strptime(raw, '%Y-%m-%d %H:%M').replace(tzinfo=SHANGHAI)
            except ValueError as exc:
                raise SourceError('Invalid intraday datetime: ' + raw) from exc
            if parsed > current:
                skipped_forming += 1
                continue
            stamp_key = parsed.strftime('%Y-%m-%d %H:%M')
            bar_datetime = stamp_key
        else:
            parsed = datetime.combine(datetime.strptime(day, '%Y-%m-%d').date(), time(15, 0), SHANGHAI)
            stamp_key = day
            bar_datetime = parsed.strftime('%Y-%m-%d %H:%M')
        if stamp_key in seen:
            raise SourceError(f'Duplicate {period} bar: ' + stamp_key)
        seen.add(stamp_key)
        values = {key: float(row[key]) for key in ('open', 'high', 'low', 'close', 'vol', 'amount')}
        if not all(math.isfinite(v) for v in values.values()):
            raise SourceError('Nonfinite bar value: ' + stamp_key)
        o, h, l, c = (values[k] for k in ('open', 'high', 'low', 'close'))
        if min(o, h, l, c) <= 0 or h < max(o, l, c) or l > min(o, h, c):
            raise SourceError('Invalid OHLC: ' + stamp_key)
        if values['vol'] < 0 or values['amount'] < 0:
            raise SourceError('Negative volume or amount: ' + stamp_key)
        if (values['vol'] < ZERO_VOLUME_EPSILON
                and values['amount'] < ZERO_VOLUME_EPSILON):
            # Suspension placeholder from the source; no trade happened that day.
            skipped_suspended += 1
            continue
        day_stamp = datetime.combine(
            datetime.strptime(day, '%Y-%m-%d').date(), time(), SHANGHAI).timestamp()
        base = dict(values, code=security['code'], market=security['market'],
                    security_id=security['security_id'], date=day)
        if period == 'day':
            base['date_stamp'] = day_stamp
        else:
            base.update(datetime=bar_datetime, date_stamp=day_stamp,
                        time_stamp=parsed.timestamp(), type=spec['type'])
        result.append(base)
    result.sort(key=lambda item: item.get('datetime', item['date']))
    if not result:
        if intraday and skipped_forming:
            raise NoDataInWindow(
                f'No completed {period} bars in the requested window; '
                'the latest bar is still forming.')
        if skipped_suspended:
            raise NoDataInWindow(
                f'No {period} bars in requested window after excluding '
                f'{skipped_suspended} zero-volume suspension placeholder(s); '
                'listing/suspension not inferred.')
        raise NoDataInWindow(f'No {period} bars in requested window; listing/suspension not inferred.')
    return result


def normalize_actions(rows: list[dict], security: dict) -> list[dict]:
    result = []
    for row in rows:
        date = datetime(int(row['year']), int(row['month']), int(row['day'])).strftime('%Y-%m-%d')
        category = int(row['category'])
        record = {k: v for k, v in row.items() if k not in ('year', 'month', 'day')}
        if category == 1:
            for key in ('fenhong', 'peigu', 'peigujia', 'songzhuangu'):
                value = float(record[key])
                if not math.isfinite(value) or value < 0:
                    raise SourceError('Invalid corporate action: ' + date)
                record[key] = value
        record.update(code=security['code'], market=security['market'],
                      security_id=security['security_id'], date=date, category=category)
        result.append(record)
    return sorted(result, key=lambda row: (row['date'], row['category']))


class TdxDailySource:
    """Each response and failed attempt is recorded before interpretation."""

    # 瞬时失败重试：批量下载时 TDX 服务器会对高频建连限流，
    # 复用连接后仍可能偶发失败，用短退避重试代替整只证券失败。
    RETRY_ATTEMPTS = 2
    RETRY_BACKOFF_SECONDS = 0.25

    def __init__(self, record: Callable, cancelled: Callable, endpoints=None,
                 api_factory=None):
        if endpoints is None:
            from QUANTAXIS.QAUtil import stock_ip_list
            preferred = [('shtdx.gtjas.com', 7709), ('jstdx.gtjas.com', 7709), ('sztdx.gtjas.com', 7709)]
            configured = [(item['ip'], item['port']) for item in stock_ip_list]
            endpoints = list(dict.fromkeys([e for e in preferred if e in configured] + configured))[:12]
        self.endpoints = list(endpoints)
        self.record, self.cancelled = record, cancelled
        self.endpoint = None
        self._api_factory = api_factory  # None → 连接时解析模块级 EvidenceTdxAPI（便于打补丁）
        # 连接复用：每个线程每个端点保留一个连接，避免 5000+ 次建连触发限流。
        self._local = threading.local()
        self._apis = []
        self._lock = threading.Lock()

    def check_cancelled(self):
        if self.cancelled():
            raise CollectionCancelled('Cancellation requested.')

    def _thread_connections(self):
        cache = getattr(self._local, 'apis', None)
        if cache is None:
            cache = {}
            self._local.apis = cache
        return cache

    def _drop(self, endpoint):
        key = (endpoint[0], endpoint[1])
        api = self._thread_connections().pop(key, None)
        if api is None:
            return
        with self._lock:
            if api in self._apis:
                self._apis.remove(api)
        try:
            api.disconnect()
        except Exception as cleanup_error:
            self.record('disconnect_failure', {'endpoint': list(endpoint)},
                        error=error_details(cleanup_error))
            if getattr(api, 'client', None):
                api.client.close()
                api.client = None

    @contextmanager
    def connection(self, endpoint):
        """复用线程内连接；失败时丢弃该连接，下次重连。"""
        self.check_cancelled()
        key = (endpoint[0], endpoint[1])
        cache = self._thread_connections()
        api = cache.get(key)
        created = api is None
        if created:
            factory = self._api_factory or EvidenceTdxAPI
            api = factory(self.record)
            cache[key] = api
            with self._lock:
                self._apis.append(api)
        try:
            if created:
                api.connect(endpoint[0], endpoint[1], time_out=3)
            yield api
        except BaseException:
            self._drop(endpoint)
            raise

    def call(self, api, operation, *args):
        self.check_cancelled()
        try:
            response = getattr(api, operation)(*args)
        except Exception as exc:
            self.record(operation, {'args': args, 'endpoint': [api.ip, api.port]},
                        error=error_details(exc))
            raise
        self.record(operation, {'args': args, 'endpoint': [api.ip, api.port]}, response=response)
        if response is None:
            raise SourceError(operation + ' returned None, not a confirmed empty response.')
        return response

    def beijing_universe(self, api):
        """Read BJ identities from the same TDX server's official config archive."""
        total = self.call(api, 'get_security_count', 2)
        if not isinstance(total, int) or not 0 < total <= 10000:
            raise SourceError('Invalid TDX BJ instrument count.')
        chunks, offset, finished = [], 0, False
        for _ in range(256):
            self.check_cancelled()
            parameters = {'filename': 'zhb.zip', 'offset': offset, 'endpoint': [api.ip, api.port]}
            try:
                response = api.get_report_file('zhb.zip', offset)
            except Exception as exc:
                self.record('get_report_file', parameters, error=error_details(exc))
                raise
            if not isinstance(response, dict):
                raise SourceError('Missing TDX configuration chunk.')
            data = bytes(response.get('chunkdata', b''))
            size = response.get('chunksize')
            self.record('get_report_file', parameters, response={'chunksize': size, 'chunk_hex': data.hex()})
            if not isinstance(size, int) or size != len(data):
                raise SourceError('TDX configuration chunk length mismatch.')
            if size == 0:
                finished = True
                break
            chunks.append(data)
            offset += size
            if offset > 16 * 1024 * 1024:
                raise SourceError('TDX configuration archive exceeds 16 MiB.')
        if not finished:
            raise SourceError('TDX configuration download did not reach its end.')
        archive_bytes = b''.join(chunks)
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            members = [info for info in archive.infolist() if info.filename.replace('\\', '/').split('/')[-1].lower() == 'tdxbjmore.cfg']
            if len(members) != 1 or members[0].file_size > 1024 * 1024:
                raise SourceError('Missing, ambiguous or oversized TDX BJ config member.')
            config_bytes = archive.read(members[0])
        text = config_bytes.decode('gbk')
        securities, excluded = {}, []
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            fields = line.split('|')
            if len(fields) < 5 or fields[0] != '44' or fields[2] != '2':
                raise SourceError(f'Unrecognized TDX BJ config record at line {number}.')
            code, name = fields[1], fields[3]
            if len(code) != 6 or not code.isdigit() or not name:
                raise SourceError(f'Invalid TDX BJ identity at line {number}.')
            if not code.startswith('920'):
                excluded.append({'code': code, 'name': name, 'reason': 'legacy code requires identity mapping'})
                continue
            sid = 'BJ:' + code
            if sid in securities:
                raise SourceError('Duplicate TDX BJ config identity: ' + sid)
            securities[sid] = dict(market='BJ', code=code, security_id=sid, name=name,
                name_raw_hex=name.encode('gbk').hex(), name_decode_status='decoded',
                protocol_market=2, volunit=None)
        if not securities:
            raise SourceError('TDX config did not supply any BJ:920 identities.')
        metadata = dict(available=True, protocol_count=total, config_records=len(securities),
            source='TDX zhb.zip/tdxbjmore.cfg', archive_sha256=hashlib.sha256(archive_bytes).hexdigest(),
            config_sha256=hashlib.sha256(config_bytes).hexdigest(), excluded=excluded,
            count_reconciliation='unverified; protocol count includes instrument types not enumerated here')
        self.record('beijing_universe', {}, response={'securities': list(securities.values()), 'coverage': metadata})
        return list(securities.values()), metadata

    def universe(self):
        errors = []
        for endpoint in self.endpoints:
            try:
                with self.connection(endpoint) as api:
                    # A count-only probe is insufficient: require a real daily response.
                    probe = self.call(api, 'get_security_bars', 9, 0, '000001', 0, 5)
                    if not isinstance(probe, list) or not probe:
                        raise SourceError('Endpoint did not supply daily bars.')
                    securities = {}
                    counts = {}
                    for market in (0, 1):
                        total = self.call(api, 'get_security_count', market)
                        if not isinstance(total, int) or not 0 < total <= 100000:
                            raise SourceError('Invalid security count.')
                        received = 0
                        market_codes = set()
                        for offset in range(0, total, 1000):
                            page = self.call(api, 'get_security_list', market, offset)
                            if not isinstance(page, list) or not page:
                                raise SourceError('Incomplete security-list page.')
                            received += len(page)
                            for row in page:
                                code = str(row['code'])
                                if len(code) != 6 or not code.isdigit() or code in market_codes:
                                    raise SourceError('Invalid/duplicate security-list identity.')
                                market_codes.add(code)
                                exchange = classify_security(market, code)
                                if exchange:
                                    sid = exchange + ':' + code
                                    if sid in securities:
                                        raise SourceError('Duplicate cross-page security identity.')
                                    securities[sid] = dict(market=exchange, code=code, security_id=sid,
                                                           name=row['name'], name_raw_hex=row.get('name_raw_hex'),
                                                           name_decode_status=row.get('name_decode_status', 'decoded'), protocol_market=market,
                                                           volunit=row.get('volunit'))
                        if received != total:
                            raise SourceError(f'Security list count mismatch: {received}/{total}')
                        counts[str(market)] = total
                    try:
                        beijing, beijing_coverage = self.beijing_universe(api)
                        for security in beijing:
                            if security['security_id'] in securities:
                                raise SourceError('TDX BJ identity conflicts with another protocol market.')
                            securities[security['security_id']] = security
                        counts['2'] = beijing_coverage['protocol_count']
                    except CollectionCancelled:
                        raise
                    except Exception as exc:
                        beijing_coverage = dict(available=False, error=error_details(exc))
                        self.record('beijing_universe_failure', {'endpoint': list(endpoint)}, error=error_details(exc))
                    self.endpoint = endpoint
                    return sorted(securities.values(), key=lambda item: item['security_id']), {
                        'source': SOURCE, 'endpoint': list(endpoint), 'protocol_counts': counts,
                        'beijing_inventory': beijing_coverage,
                        'market_counts': {m: sum(s['market'] == m for s in securities.values()) for m in ('SH', 'SZ', 'BJ')},
                        'universe_semantics': 'current TDX security-list snapshot',
                        'historical_membership': 'unsupported',
                        'calendar_coverage': 'unverified; no suspension/listing dates inferred',
                    }
            except CollectionCancelled:
                raise
            except Exception as exc:
                errors.append({'endpoint': list(endpoint), 'type': type(exc).__name__, 'message': str(exc)})
                self.record('universe_attempt', {'endpoint': list(endpoint)}, error=errors[-1])
        raise SourceError('No TDX endpoint supplied a complete universe: ' + repr(errors))

    def _download_rows(self, api, category, security, start, max_pages):
        """Page newest-first until the requested start or the source is exhausted.

        Returns ``(rows, complete)``. ``complete`` is False when the page cap was
        reached first, so intraday callers can record an explicit partial range
        instead of pretending the full history exists.
        """
        rows, complete = [], False
        for page_index in range(max_pages):
            offset = page_index * 800
            page = self.call(api, 'get_security_bars', category,
                             security['protocol_market'], security['code'], offset, 800)
            if not isinstance(page, list):
                raise SourceError('Bar response is not a list.')
            rows.extend(page)
            if not page or len(page) < 800:
                complete = True
                break
            if min(str(row['datetime'])[:10] for row in page) <= start:
                complete = True
                break
        return rows, complete

    def fetch_period(self, security: dict, start: str, end: str, period: str = 'day',
                     now: datetime | None = None):
        """Fetch one period; returns ``(bars, actions, endpoint, coverage)``."""
        if period not in PERIODS:
            raise SourceError('Unsupported period: ' + str(period))
        spec = PERIODS[period]
        max_pages = 20 if period == 'day' else 40
        errors = []
        data_errors = []
        endpoints = list(dict.fromkeys(([self.endpoint] if self.endpoint else []) + self.endpoints))[:3]
        for endpoint in endpoints:
            attempt = 0
            while True:
                attempt += 1
                try:
                    with self.connection(endpoint) as api:
                        rows, complete = self._download_rows(
                            api, spec['category'], security, start, max_pages)
                        if period == 'day' and not complete:
                            raise SourceError('Daily page limit reached before requested start.')
                        bars = normalize_period_bars(rows, security, start, end, period, now=now)
                        actions = []
                        if period == 'day':
                            response = self.call(api, 'get_xdxr_info',
                                                 security['protocol_market'], security['code'])
                            if not isinstance(response, list):
                                raise SourceError('Corporate-action response is not a list.')
                            actions = normalize_actions(response, security)
                    # 连接被复用，记住可用端点以减少后续切换
                    self.endpoint = endpoint
                    return bars, actions, list(endpoint), ('full' if complete else 'partial')
                except CollectionCancelled:
                    raise
                except Exception as exc:
                    if isinstance(exc, NoDataInWindow):
                        data_errors.append(exc)
                    else:
                        errors.append({'endpoint': list(endpoint), 'type': type(exc).__name__,
                                       'message': str(exc), 'attempt': attempt})
                        self.record('security_attempt',
                                    {'security_id': security['security_id']},
                                    error=errors[-1])
                    # 确定性缺口不重试；瞬时错误短退避重试，避免整只证券失败
                    if isinstance(exc, NoDataInWindow) or attempt > self.RETRY_ATTEMPTS:
                        break
                    _time.sleep(self.RETRY_BACKOFF_SECONDS * attempt)
        if data_errors:
            # A successful source response with no traded bar in the window is a
            # deterministic gap (suspension/halt/new listing), not a fetch fault.
            # Preserve the full per-endpoint errors for diagnosis.
            raise NoDataInWindow('TDX security has no traded bars in window: ' + repr(errors))
        raise SourceError('TDX security download failed: ' + repr(errors))

    def close(self) -> None:
        """关闭本线程与已登记的所有复用连接（每个连接只断一次）。"""
        for endpoint in list(self._thread_connections()):
            self._drop(endpoint)
        with self._lock:
            apis, self._apis = list(self._apis), []
        for api in apis:
            try:
                api.disconnect()
            except Exception as cleanup_error:
                self.record('disconnect_failure', {}, error=error_details(cleanup_error))

    def fetch(self, security: dict, start: str, end: str):
        """Backward-compatible daily fetch returning ``(bars, actions, endpoint)``."""
        bars, actions, endpoint, _ = self.fetch_period(security, start, end, 'day')
        return bars, actions, endpoint
