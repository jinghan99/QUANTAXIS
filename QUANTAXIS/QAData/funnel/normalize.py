"""Canonicalize existing RAW/QFQ documents using declared units and exact hashes.

No collection, write, adjustment recalculation or exchange-calendar inference occurs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import math
from typing import Any

import pandas as pd

BAR_FIELDS = ('open', 'high', 'low', 'close', 'vol', 'amount', 'code', 'market', 'security_id', 'date', 'date_stamp')


def digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class CanonicalWindow:
    frame: pd.DataFrame
    metadata: dict[str, Any]


def canonical_qfq_window(qfq_rows: list[dict[str, Any]], raw_rows: list[dict[str, Any]], *,
                         security_id: str, snapshot_id: str, anchor: date) -> CanonicalWindow:
    if not qfq_rows or len(qfq_rows) != len(raw_rows):
        raise ValueError('RAW/QFQ full windows missing or unequal')
    raw_bars = [{key: row[key] for key in BAR_FIELDS} for row in raw_rows]
    raw_version = digest(raw_bars)
    for source, normalized in zip(raw_rows, raw_bars):
        if source.get('adjustment') != 'raw' or digest(normalized) != source.get('content_hash'):
            raise ValueError('RAW content hash/adjustment mismatch')
    records = []
    available = []
    algorithms, actions_versions, sources, qfq_hashes = set(), set(), set(), []
    units = {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'}
    for adjusted, raw in zip(qfq_rows, raw_rows):
        day = date.fromisoformat(adjusted['date'])
        if day.isoformat() != adjusted['date'] or adjusted['date'] != raw['date'] or day > anchor:
            raise ValueError('RAW/QFQ date mismatch, noncanonical date or future bar')
        for row in (adjusted, raw):
            if (row['security_id'] != security_id or row['market'] + ':' + row['code'] != security_id
                    or row.get('units') != units):
                raise ValueError('Explicit identity/declared CNY and 100-share-lot units required')
            numbers = [row[key] for key in ('open', 'high', 'low', 'close', 'vol', 'amount')]
            if any(isinstance(v, (bool, str)) or not math.isfinite(v) for v in numbers):
                raise ValueError('Nonfinite or nonnumeric market value')
            if min(numbers[:4]) <= 0 or min(numbers[4:]) < 0:
                raise ValueError('Nonpositive price or negative volume/amount')
            if row['high'] < max(row['open'], row['close'], row['low']) or row['low'] > min(row['open'], row['close'], row['high']):
                raise ValueError('Illegal OHLC envelope')
            stamp = datetime.fromisoformat(row['fetched_at'])
            if stamp.utcoffset() is None:
                raise ValueError('Fetch timestamp requires timezone')
            available.append(stamp)
        if (adjusted.get('snapshot_id') != snapshot_id or adjusted.get('anchor') != anchor.isoformat()
                or adjusted.get('adjustment') != 'qfq' or adjusted.get('raw_version') != raw_version):
            raise ValueError('QFQ snapshot/anchor/RAW window version mismatch')
        if adjusted['vol'] != raw['vol'] or adjusted['amount'] != raw['amount']:
            raise ValueError('QFQ must preserve the collected volume and amount contract')
        adj = adjusted['adj']
        if isinstance(adj, bool) or not math.isfinite(adj) or adj <= 0:
            raise ValueError('Invalid adjustment factor')
        for key in ('open', 'high', 'low', 'close'):
            if not math.isclose(adjusted[key], raw[key] * adj, rel_tol=1e-9, abs_tol=1e-8):
                raise ValueError('QFQ price does not match its RAW price and adjustment factor')
        original = {key: adjusted[key] for key in BAR_FIELDS}
        original.update(adj=adj, snapshot_id=snapshot_id, adjustment='qfq', anchor=adjusted['anchor'],
                        algorithm=adjusted['algorithm'], raw_version=adjusted['raw_version'],
                        actions_version=adjusted['actions_version'], units=adjusted['units'])
        if digest(original) != adjusted['content_hash']:
            raise ValueError('QFQ content hash mismatch')
        algorithms.add(adjusted['algorithm'])
        actions_versions.add(adjusted['actions_version'])
        sources.add(adjusted['source'])
        qfq_hashes.append(adjusted['content_hash'])
        records.append(dict(date=day, security_id=security_id, open=float(adjusted['open']),
                            high=float(adjusted['high']), low=float(adjusted['low']), close=float(adjusted['close']),
                            volume=float(adjusted['vol']) * 100, amount=float(adjusted['amount'])))
    days = tuple(row['date'] for row in records)
    if days != tuple(sorted(set(days))) or days[-1] != anchor:
        raise ValueError('Duplicate, unsorted, stale or incomplete as-of window')
    if abs(float(qfq_rows[-1]['adj']) - 1) > 1e-12:
        raise ValueError('QFQ anchor factor is not one')
    if len(algorithms) != 1 or len(actions_versions) != 1 or len(sources) != 1 or not next(iter(actions_versions)):
        raise ValueError('Mixed/missing algorithm, corporate-action version or source')
    return CanonicalWindow(pd.DataFrame(records), dict(
        security_id=security_id, snapshot_id=snapshot_id, anchor=anchor.isoformat(),
        source=next(iter(sources)), adjustment_method=next(iter(algorithms)),
        raw_version=raw_version, actions_version=next(iter(actions_versions)),
        qfq_content_version=digest(qfq_hashes), available_at=max(available).isoformat(),
        volume_unit='shares', amount_unit='yuan', bars=len(records),
        first_date=days[0].isoformat(), last_date=days[-1].isoformat(),
        calendar_coverage='not_verified_by_normalizer',
    ))
