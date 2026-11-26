"""TDX official daily archive input; business persistence stays in QASU."""
from __future__ import annotations

import hashlib
import json
import re
import struct
import time
import zipfile
from pathlib import Path
from urllib.request import Request, build_opener

from QUANTAXIS.QAFetch.tdx_daily import (
    CollectionCancelled, SourceError, TdxDailySource, error_details,
    normalize_actions, normalize_bars,
)

ARCHIVE_URL = 'https://data.tdx.com.cn/vipdoc/hsjday.zip'
DAY_RECORD = struct.Struct('<IIIIIfII')
CHUNK_SIZE = 1024 * 1024


class TdxArchiveDailySource(TdxDailySource):
    """Cache original input bytes, read .day files, and fetch actions from TDX."""

    def __init__(self, record, cancelled, cache_directory: Path, start_date: str,
                 end_date: str, progress=None):
        super().__init__(record, cancelled)
        self.cache_directory = Path(cache_directory)
        self.start_date, self.end_date = start_date, end_date
        self.progress = progress
        self.archive = None
        self.archive_metadata = {}
        self.members = {}
        self.opener = build_opener()

    def update_progress(self, **fields):
        if self.progress:
            self.progress(**fields)

    def _hash_file(self, path):
        hasher = hashlib.sha256()
        with path.open('rb') as stream:
            while True:
                self.check_cancelled()
                data = stream.read(CHUNK_SIZE)
                if not data:
                    break
                hasher.update(data)
        return hasher.hexdigest()

    def _load_archive(self):
        self.check_cancelled()
        with self.opener.open(Request(ARCHIVE_URL, method='HEAD'), timeout=15) as response:
            size = int(response.headers['Content-Length'])
            etag = response.headers.get('ETag')
            modified = response.headers.get('Last-Modified')
        if not 0 < size <= 4 * 1024 * 1024 * 1024 or not (etag or modified):
            raise SourceError('Archive size/version headers are unavailable or invalid.')
        identity = dict(url=ARCHIVE_URL, size=size, etag=etag, last_modified=modified)
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
        folder = self.cache_directory / key
        folder.mkdir(parents=True, exist_ok=True)
        target, partial, receipt = folder/'hsjday.zip', folder/'hsjday.zip.part', folder/'archive.json'
        self.record('archive_headers', {}, response=identity)
        if target.exists():
            if not receipt.is_file():
                raise SourceError('Archive cache lacks its provenance receipt; bytes preserved.')
            previous = json.loads(receipt.read_text(encoding='utf-8'))
            if previous.get('identity') != identity or target.stat().st_size != size:
                raise SourceError('Archive cache version/size mismatch; bytes preserved.')
            self.update_progress(phase='archive_verify', archive_bytes=size, archive_total_bytes=size)
            checksum = self._hash_file(target)
            if checksum != previous.get('sha256'):
                raise SourceError('Archive cache SHA256 mismatch; bytes preserved.')
        else:
            offset = partial.stat().st_size if partial.exists() else 0
            if offset > size:
                raise SourceError('Partial archive exceeds advertised size; bytes preserved.')
            self.update_progress(phase='archive_download', archive_bytes=offset, archive_total_bytes=size)
            if offset < size:
                headers = {'Accept-Encoding': 'identity'}
                if offset:
                    headers.update(Range=f'bytes={offset}-', **{'If-Range': etag or modified})
                with self.opener.open(Request(ARCHIVE_URL, headers=headers), timeout=15) as response:
                    if (offset and response.status != 206) or (not offset and response.status != 200):
                        raise SourceError('Archive server did not honor the requested download range.')
                    if offset:
                        expected = f'bytes {offset}-{size-1}/{size}'
                        if response.headers.get('Content-Range') != expected:
                            raise SourceError('Archive Content-Range does not match the partial file.')
                    if etag and response.headers.get('ETag') != etag:
                        raise SourceError('Archive changed during download; partial input preserved.')
                    updated = time.monotonic()
                    with partial.open('ab') as stream:
                        while True:
                            self.check_cancelled()
                            data = response.read(CHUNK_SIZE)
                            if not data:
                                break
                            stream.write(data)
                            offset += len(data)
                            if offset > size:
                                raise SourceError('Archive exceeded advertised length.')
                            if time.monotonic() - updated >= 1:
                                self.update_progress(phase='archive_download', archive_bytes=offset,
                                                     archive_total_bytes=size)
                                updated = time.monotonic()
            if not partial.is_file() or partial.stat().st_size != size:
                raise SourceError('Archive download is incomplete; partial input retained for resume.')
            checksum = self._hash_file(partial)
            temporary = receipt.with_suffix('.json.tmp')
            temporary.write_text(json.dumps(dict(identity=identity, sha256=checksum),
                                            ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(receipt)
            partial.replace(target)
        self.archive_metadata = dict(identity, sha256=checksum, cache_file=str(target),
                                     proxy_mode='urllib system/environment configuration')
        self.archive = zipfile.ZipFile(target)
        self.record('archive_manifest', {}, response=self.archive_metadata)

    def _rows(self, info):
        if info.file_size > 4 * 1024 * 1024 or info.file_size % DAY_RECORD.size:
            raise SourceError('Invalid or oversized .day member: ' + info.filename)
        data = self.archive.read(info)  # ZipFile validates member CRC.
        return list(DAY_RECORD.iter_unpack(data))

    def universe(self):
        online, coverage = super().universe()
        names = {row['security_id']: row for row in online}
        self._load_archive()
        first, last = int(self.start_date.replace('-', '')), int(self.end_date.replace('-', ''))
        result, excluded = {}, []
        candidates = 0
        for info in self.archive.infolist():
            self.check_cancelled()
            name = info.filename.replace('\\', '/')
            match = re.fullmatch(r'(sh|sz|bj)/lday/(sh|sz|bj)(\d{6})\.day', name, re.IGNORECASE)
            if not match:
                continue
            market, filename_market, code = match.group(1).upper(), match.group(2).upper(), match.group(3)
            if market != filename_market:
                raise SourceError('Archive directory and filename markets disagree.')
            stock = ((market == 'SH' and code.startswith(('60', '68'))) or
                     (market == 'SZ' and code.startswith(('00', '30'))) or
                     (market == 'BJ' and code.startswith('920')))
            if not stock:
                continue
            candidates += 1
            sid = market + ':' + code
            if sid in self.members:
                raise SourceError('Duplicate archive security identity: ' + sid)
            rows = self._rows(info)
            dates = [row[0] for row in rows]
            if not any(first <= value <= last for value in dates):
                excluded.append(dict(security_id=sid, reason='no source records inside requested window',
                                     first_date=min(dates) if dates else None,
                                     last_date=max(dates) if dates else None))
                continue
            self.members[sid] = info
            result[sid] = dict(names.get(sid) or dict(
                market=market, code=code, security_id=sid, name=None,
                name_raw_hex=None, name_decode_status='unavailable_historical_name',
                protocol_market={'SH': 1, 'SZ': 0, 'BJ': 2}[market], volunit=None))
            if candidates % 100 == 0:
                self.update_progress(phase='archive_inventory', archive_members_inspected=candidates)
        coverage = dict(coverage,
            universe_semantics='TDX official .day identities having records in the requested window',
            archive=self.archive_metadata, archive_candidates=candidates,
            archive_window_candidates=len(result), archive_window_excluded=len(excluded),
            market_counts={m: sum(s['market'] == m for s in result.values()) for m in ('SH', 'SZ', 'BJ')},
            historical_membership='archive identities available; PIT membership/rename history unverified')
        self.record('archive_inventory', {}, response={'coverage': coverage, 'excluded': excluded,
                                                      'securities': list(result.values())})
        return sorted(result.values(), key=lambda row: row['security_id']), coverage

    def fetch(self, security, start, end):
        self.check_cancelled()
        info = self.members.get(security['security_id'])
        if info is None:
            raise SourceError('Security is absent from the archive inventory.')
        records = []
        for day, opening, high, low, close, amount, shares, reserved in self._rows(info):
            date_text = str(day)
            if len(date_text) != 8:
                raise SourceError('Invalid .day date.')
            date_text = date_text[:4] + '-' + date_text[4:6] + '-' + date_text[6:]
            if start <= date_text <= end:
                records.append(dict(datetime=date_text+' 15:00', open=opening/100,
                    high=high/100, low=low/100, close=close/100, vol=shares/100, amount=amount))
        bars = normalize_bars(records, security, start, end)
        endpoints = list(dict.fromkeys(([self.endpoint] if self.endpoint else []) + self.endpoints))[:3]
        errors = []
        for endpoint in endpoints:
            try:
                with self.connection(endpoint) as api:
                    actions = self.call(api, 'get_xdxr_info', security['protocol_market'], security['code'])
                    if not isinstance(actions, list):
                        raise SourceError('Corporate-action response is not a list.')
                    provenance = dict(raw=dict(url=ARCHIVE_URL, archive_sha256=self.archive_metadata['sha256'],
                        member=info.filename, member_crc32=info.CRC),
                        actions=dict(host=endpoint[0], port=endpoint[1]))
                    return bars, normalize_actions(actions, security), provenance
            except CollectionCancelled:
                raise
            except Exception as exc:
                errors.append(dict(endpoint=list(endpoint), **error_details(exc)))
                self.record('archive_actions_failure', {'security_id': security['security_id']}, error=errors[-1])
        raise SourceError('TDX actions unavailable for archived security: ' + repr(errors))

    def close(self):
        if self.archive is not None:
            self.archive.close()
