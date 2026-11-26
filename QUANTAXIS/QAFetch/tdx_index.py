"""TDX daily bars for the four market-overview headline indices.

This is a read-only source adapter. Persistence belongs to
``QUANTAXIS.QASU.index_daily``. The TDX protocol reports index volume in
100-lot units while the existing ``index_day`` rows (Alpha300 import) store
shares; :data:`VOLUME_MULTIPLIER` converts to the stored unit. ``amount`` is
already CNY.

The 2026-10-23 overlap was compared against the existing Alpha300 rows before
this module was added: close, amount and ``vol * 10000`` matched, so TDX rows
can extend the same series without redefining its units.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pytdx.hq import TdxHq_API

SHANGHAI = ZoneInfo('Asia/Shanghai')
DAY_CATEGORY = 9
MAX_PAGES = 5
PAGE_SIZE = 800
VOLUME_MULTIPLIER = 10000
SOURCE = 'tdx_index_daily'
DEFAULT_ENDPOINTS = (
    ('shtdx.gtjas.com', 7709),
    ('jstdx.gtjas.com', 7709),
    ('sztdx.gtjas.com', 7709),
)
HEADLINE = (
    {'symbol': '000001.SH', 'market': 'SH', 'code': '000001',
     'protocol_market': 1, 'name': '上证指数', 'category': '宽基'},
    {'symbol': '399001.SZ', 'market': 'SZ', 'code': '399001',
     'protocol_market': 0, 'name': '深证成指', 'category': '宽基'},
    {'symbol': '399006.SZ', 'market': 'SZ', 'code': '399006',
     'protocol_market': 0, 'name': '创业板指', 'category': '宽基'},
    {'symbol': '899050.BJ', 'market': 'BJ', 'code': '899050',
     'protocol_market': 2, 'name': '北证50', 'category': '宽基'},
)
DEFINITIONS = {item['symbol']: item for item in HEADLINE}


class IndexSourceError(RuntimeError):
    """TDX did not return usable index bars."""


def latest_closed_day(now: datetime | None = None) -> date:
    """Latest weekday whose daily bar can be considered complete."""
    current = now or datetime.now(SHANGHAI)
    day = current.date() if current.hour >= 15 else current.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _definitions(symbols=None):
    if symbols is None:
        return list(HEADLINE)
    unknown = sorted(set(symbols) - set(DEFINITIONS))
    if unknown:
        raise IndexSourceError('Unknown index symbol: ' + ', '.join(unknown))
    return [DEFINITIONS[symbol] for symbol in symbols]


def _download_rows(api, definition, start, max_pages=MAX_PAGES):
    """Page newest-first until the requested start or the source is exhausted."""
    rows = []
    for page_index in range(max_pages):
        page = api.get_index_bars(DAY_CATEGORY, definition['protocol_market'],
                                  definition['code'], page_index * PAGE_SIZE, PAGE_SIZE)
        if not isinstance(page, list):
            raise IndexSourceError('Index bar response is not a list: ' + definition['symbol'])
        rows.extend(page)
        if not page or len(page) < PAGE_SIZE:
            break
        if min(str(row['datetime'])[:10] for row in page) <= start:
            break
    return rows


def index_document(definition, row, endpoint=None):
    """Validate one protocol row and map it to the stored ``index_day`` schema."""
    raw = str(row.get('datetime', ''))
    day = raw[:10]
    try:
        datetime.strptime(day, '%Y-%m-%d')
    except ValueError as exc:
        raise IndexSourceError('Invalid index bar datetime: ' + raw) from exc
    values = {key: float(row[key]) for key in ('open', 'high', 'low', 'close', 'vol', 'amount')}
    if not all(math.isfinite(value) for value in values.values()):
        raise IndexSourceError('Nonfinite index bar value: ' + day)
    open_, high, low, close = (values[key] for key in ('open', 'high', 'low', 'close'))
    if min(open_, high, low, close) <= 0 or high < max(open_, low, close) or low > min(open_, high, close):
        raise IndexSourceError('Invalid index OHLC: ' + day)
    if values['vol'] < 0 or values['amount'] < 0:
        raise IndexSourceError('Negative index volume or amount: ' + day)
    stamp = datetime.combine(datetime.strptime(day, '%Y-%m-%d').date(), time(), SHANGHAI)
    return {
        'symbol': definition['symbol'], 'market': definition['market'],
        'code': definition['code'], 'name': definition['name'],
        'category': definition['category'], 'date': day,
        'date_stamp': stamp.timestamp(),
        'open': open_, 'high': high, 'low': low, 'close': close,
        'volume': values['vol'] * VOLUME_MULTIPLIER, 'amount': values['amount'],
        'source': SOURCE, 'source_endpoint': list(endpoint) if endpoint else None,
        'units': {'price': 'CNY', 'volume': 'shares', 'amount': 'CNY'},
    }


def normalize_index_bars(rows, definition, start, end, endpoint=None):
    """Filter to an inclusive date window, validate and sort ascending."""
    result, seen = [], set()
    for row in rows:
        day = str(row.get('datetime', ''))[:10]
        if not start <= day <= end:
            continue
        if day in seen:
            raise IndexSourceError('Duplicate index bar: ' + definition['symbol'] + ' ' + day)
        seen.add(day)
        result.append(index_document(definition, row, endpoint))
    if not result:
        raise IndexSourceError(
            f'No index bars in requested window for {definition["symbol"]} ({start}..{end}).')
    result.sort(key=lambda item: item['date'])
    return result


def fetch_index_day(symbols=None, start=None, end=None, endpoints=None,
                    timeout=6.0, max_pages=MAX_PAGES):
    """Fetch validated daily rows for the requested index symbols."""
    definitions = _definitions(symbols)
    end_date = date.fromisoformat(end) if isinstance(end, str) else (end or latest_closed_day())
    start_date = (date.fromisoformat(start) if isinstance(start, str)
                  else (start or end_date - timedelta(days=30)))
    if start_date > end_date:
        raise IndexSourceError('start must not be after end.')
    start_text, end_text = start_date.isoformat(), end_date.isoformat()
    rows, errors = [], []
    for endpoint in (endpoints or DEFAULT_ENDPOINTS):
        api = TdxHq_API(heartbeat=False)
        try:
            if not api.connect(endpoint[0], endpoint[1], time_out=timeout):
                raise IndexSourceError('TDX connect failed: ' + repr(endpoint))
            for definition in definitions:
                raw = _download_rows(api, definition, start_text, max_pages)
                rows.extend(normalize_index_bars(raw, definition, start_text, end_text,
                                                 endpoint))
            return rows, {'source': 'TDX', 'endpoint': list(endpoint),
                          'symbols': [item['symbol'] for item in definitions],
                          'start': start_text, 'end': end_text}
        except Exception as exc:  # keep every endpoint failure visible
            errors.append({'endpoint': list(endpoint), 'type': type(exc).__name__,
                           'message': str(exc)})
        finally:
            try:
                api.disconnect()
            except Exception:
                pass
    raise IndexSourceError('TDX index download failed: ' + repr(errors))
