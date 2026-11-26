"""Read and validate Alpha300 daily K-line partitions (read-only).

Source layout::

    <root>/1_kline_data/daily_unadjusted/dt=YYYYMMDD/data.parquet

The dataset stores ``volume`` in shares and ``amount`` in ten-thousand yuan,
while this project stores daily ``stock_day`` rows with ``vol`` in 100-share
lots and ``amount`` in CNY.  Prices and ``vol`` are kept exactly; ``vol`` may
therefore carry a fractional lot (60 shares -> 0.6) instead of the truncated
integer lots that the TDX collector stores.

The module deliberately does not import :mod:`QUANTAXIS`: that import runs
QIFI/WebServer initialisation which creates MongoDB indexes.  The CLI loads
this file directly so a dry run cannot touch the shared database.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, time as clock, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

SHANGHAI = ZoneInfo('Asia/Shanghai')
SYMBOL = re.compile(r'^(?P<code>[0-9]{6})\.(?P<market>SH|SZ|BJ)$')
SOURCE = 'alpha300_kline_daily_unadjusted'
UNITS = {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'}
COLUMNS = ('symbol', 'time', 'open', 'high', 'low', 'close', 'volume', 'amount')
READ_RETRIES = 4
READ_DELAY = 2.0
EPSILON = 1e-9


class Alpha300Error(ValueError):
    """Invalid, incomplete or unreadable Alpha300 partition."""


@dataclass(frozen=True)
class Partition:
    day: str
    parquet: Path


@dataclass
class PartitionRows:
    day: str
    parquet: str
    rows: list[dict]
    skipped_suspended: int
    fractional_lots: int


def default_root() -> Path:
    configured = os.getenv('ALPHA300_ROOT')
    if configured:
        return Path(configured).expanduser()
    return Path('/mnt/nfs/fn/workspace/LightGBM_Alpha300')


def _retry(operation, label: str):
    """Retry NFS reads; the mount intermittently returns a stale handle."""
    last = None
    for attempt in range(READ_RETRIES):
        try:
            return operation()
        except (PermissionError, OSError) as exc:
            last = exc
            if attempt + 1 < READ_RETRIES:
                time.sleep(READ_DELAY)
    raise Alpha300Error(f'无法读取 {label}: {type(last).__name__}: {last}') from last


def _iso_day(stamp: str) -> str:
    return f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}'


def partitions(root=None, start: str | None = None, end: str | None = None) -> list[Partition]:
    """List daily partitions in ``[start, end]`` without reading parquet data."""
    base = Path(root or default_root()) / '1_kline_data' / 'daily_unadjusted'
    if not base.is_dir():
        raise Alpha300Error(f'Alpha300 分区目录不存在: {base}')

    def scan():
        return sorted(entry for entry in base.iterdir() if entry.is_dir())

    entries = _retry(scan, str(base))
    result = []
    for entry in entries:
        if not entry.name.startswith('dt='):
            continue
        stamp = entry.name[3:]
        try:
            datetime.strptime(stamp, '%Y%m%d')
        except ValueError as exc:
            raise Alpha300Error(f'非法分区名: {entry.name}') from exc
        day = _iso_day(stamp)
        if (start and day < start) or (end and day > end):
            continue
        parquet = entry / 'data.parquet'
        if not _retry(parquet.is_file, str(parquet)):
            raise Alpha300Error(f'分区缺少 data.parquet: {parquet}')
        result.append(Partition(day, parquet))
    if not result:
        raise Alpha300Error(f'没有符合范围的分区: {start or "-"} ~ {end or "-"}')
    return result


def _digest(core: dict) -> str:
    payload = json.dumps(core, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _number(value, field: str, day: str, symbol: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise Alpha300Error(f'{day} {symbol} {field} 不是数值: {value!r}') from exc
    if not math.isfinite(number):
        raise Alpha300Error(f'{day} {symbol} {field} 非有限值: {value!r}')
    return number


def normalize_frame(day: str, frame: pd.DataFrame, source_file: str,
                    fetched_at: str | None = None) -> PartitionRows:
    """Validate one partition and convert it to ``stock_day`` documents."""
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise Alpha300Error(f'非法交易日: {day}') from exc
    missing = [column for column in COLUMNS if column not in frame.columns]
    if missing:
        raise Alpha300Error(f'{day} 缺少列: {", ".join(missing)}')
    if frame.empty:
        raise Alpha300Error(f'{day} 分区为空')

    stamps = pd.to_datetime(frame['time'], errors='coerce')
    if stamps.isna().any():
        raise Alpha300Error(f'{day} 存在无法解析的 time')
    foreign = stamps.dt.strftime('%Y-%m-%d') != day
    if foreign.any():
        sample = stamps[foreign].dt.strftime('%Y-%m-%d').head(3).tolist()
        raise Alpha300Error(f'{day} 分区内含其他交易日: {sample}')

    duplicated = frame['symbol'][frame['symbol'].duplicated()].unique().tolist()
    if duplicated:
        raise Alpha300Error(f'{day} 存在重复证券: {duplicated[:5]}')

    stamp = datetime.combine(date.fromisoformat(day), clock(0), tzinfo=SHANGHAI).timestamp()
    stamped_at = fetched_at or datetime.now(timezone.utc).isoformat()
    rows, skipped, fractional = [], 0, 0
    for row in frame.itertuples(index=False):
        symbol = str(row.symbol)
        match = SYMBOL.fullmatch(symbol)
        if match is None:
            raise Alpha300Error(f'{day} 非法证券代码: {symbol}')
        code, market = match.group('code'), match.group('market')
        open_, high, low, close = (
            _number(row.open, 'open', day, symbol), _number(row.high, 'high', day, symbol),
            _number(row.low, 'low', day, symbol), _number(row.close, 'close', day, symbol))
        volume = _number(row.volume, 'volume', day, symbol)
        amount = _number(row.amount, 'amount', day, symbol)
        if min(open_, high, low, close) <= 0:
            raise Alpha300Error(f'{day} {symbol} 价格必须为正: {open_}/{high}/{low}/{close}')
        if high < max(open_, low, close) or low > min(open_, high, close):
            raise Alpha300Error(f'{day} {symbol} OHLC 不合法: {open_}/{high}/{low}/{close}')
        if volume < 0 or amount < 0:
            raise Alpha300Error(f'{day} {symbol} 成交量/成交额不能为负: {volume}/{amount}')
        if volume <= EPSILON and amount <= EPSILON:
            skipped += 1
            continue
        lots = volume / 100.0
        if abs(lots - round(lots)) > EPSILON:
            fractional += 1
        core = {
            'code': code, 'market': market, 'security_id': f'{market}:{code}',
            'date': day, 'date_stamp': stamp,
            'open': open_, 'high': high, 'low': low, 'close': close,
            'vol': round(lots, 4), 'amount': round(amount * 10000.0, 2),
        }
        document = dict(core)
        document.update(content_hash=_digest(core), adjustment='raw',
                        source=SOURCE, units=dict(UNITS),
                        source_file=source_file, fetched_at=stamped_at)
        rows.append(document)
    if not rows:
        raise Alpha300Error(f'{day} 剔除停牌占位后没有可写入行')
    rows.sort(key=lambda item: (item['market'], item['code']))
    return PartitionRows(day=day, parquet=source_file, rows=rows,
                         skipped_suspended=skipped, fractional_lots=fractional)


def read_partition(partition: Partition, fetched_at: str | None = None) -> PartitionRows:
    frame = _retry(lambda: pd.read_parquet(partition.parquet), str(partition.parquet))
    return normalize_frame(partition.day, frame, str(partition.parquet), fetched_at)
