"""Bounded, read-only market-data queries for the desk UI.

The repository only reads the collections written by ``daily_collection``.
QFQ requests read ``stock_day_qfq`` snapshots; when a security has no QFQ
snapshot the caller gets an explicit ``Unavailable`` instead of RAW data.
"""
from __future__ import annotations

import re
import statistics
import threading
from datetime import date, timedelta

IDENTITY = re.compile(r'^(SH|SZ|BJ):([0-9]{6})$')
ISO_DATE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
ADJUSTMENTS = ('raw', 'qfq')
MINUTE_FREQS = ('1min', '5min', '15min', '30min', '60min')
MAX_BARS = 2000
MAX_MINUTE_BARS = 500
MAX_WINDOW_DAYS = 3660
# TDX writes ~5.877e-39 as a zero-volume suspension placeholder. Such a bar is
# not a trade and must not enter breadth, distribution or limit statistics.
SUSPENDED_VOLUME_EPSILON = 1e-30
OVERVIEW_BOARDS = ('all', 'sh', 'sz', 'bj', 'cyb', 'kcb')
OVERVIEW_SORTS = ('change_pct', 'amount', 'price', 'code')
INDEX_DEFS = (
    {'key': 'sh', 'label': '上证', 'symbol': '000001.SH'},
    {'key': 'sz', 'label': '深证', 'symbol': '399001.SZ'},
    {'key': 'bj50', 'label': '北证50', 'symbol': '899050.BJ'},
    {'key': 'cyb', 'label': '创业', 'symbol': '399006.SZ'},
)
DISTRIBUTION = (
    ('limit_down', '跌停'), ('m8', '-8%'), ('m6', '-6%'), ('m4', '-4%'),
    ('m2', '-2%'), ('zero', '0'), ('p2', '2%'), ('p4', '4%'),
    ('p6', '6%'), ('p8', '8%'), ('limit_up', '涨停'),
)
PROJECTION = {'_id': 0, 'date': 1, 'market': 1, 'code': 1, 'security_id': 1,
              'open': 1, 'high': 1, 'low': 1, 'close': 1,
              'vol': 1, 'amount': 1, 'adj': 1, 'anchor': 1}
MINUTE_PROJECTION = {'_id': 0, 'datetime': 1, 'market': 1, 'code': 1,
                     'security_id': 1, 'type': 1, 'open': 1, 'high': 1,
                     'low': 1, 'close': 1, 'vol': 1, 'amount': 1, 'units': 1}


def limit_ratio(market, code, name=''):
    """A-share daily price-limit ratio for the current board rules."""
    upper = (name or '').upper()
    star = code.startswith(('300', '301', '688', '689'))
    if market == 'BJ':
        return 0.30
    if star:
        return 0.20
    if 'ST' in upper:
        return 0.05
    return 0.10


def distribution_key(change_pct, limit_up=False, limit_down=False):
    """Map a daily change into one of the 11 overview buckets."""
    if limit_down:
        return 'limit_down'
    if limit_up:
        return 'limit_up'
    if change_pct <= -8:
        return 'm8'
    if change_pct <= -6:
        return 'm6'
    if change_pct <= -4:
        return 'm4'
    if change_pct <= -2:
        return 'm2'
    if change_pct <= 0:
        return 'zero'
    if change_pct <= 2:
        return 'p2'
    if change_pct <= 4:
        return 'p4'
    if change_pct <= 6:
        return 'p6'
    if change_pct <= 8:
        return 'p8'
    return 'limit_up'


def rating_score(up, down, flat, limit_up, limit_down, median_pct):
    """1..10 market-health score derived only from observable breadth."""
    total = up + down + flat
    if not total:
        return 5.0
    up_ratio = up / total
    balance = (limit_up - limit_down) / total
    score = 5 + (up_ratio - 0.5) * 10 + median_pct * 0.15 + balance * 40
    return round(min(10.0, max(1.0, score)), 1)


def rating_advice(score):
    if score >= 8:
        return '大盘走势良好，积极参与'
    if score >= 6:
        return '震荡偏强，关注结构性机会'
    if score >= 4:
        return '震荡分化，控制仓位'
    if score >= 2:
        return '走势偏弱，谨慎观望'
    return '弱势防守，等待企稳'


class QueryError(ValueError):
    """Request parameters are invalid."""


class NotFound(LookupError):
    """Requested security does not exist in the reference list."""


class Unavailable(RuntimeError):
    """Requested data is not collected; no source substitution is attempted."""


def parse_identity(value):
    """Return (market, code) for ``SH:600000`` style identities."""
    match = IDENTITY.fullmatch(value or '')
    if not match:
        raise QueryError('security must look like SH:600000, SZ:000001 or BJ:920002.')
    return match.group(1), match.group(2)


def parse_window(start, end):
    """Validate an inclusive YYYY-MM-DD window; defaults to the last 180 days."""
    if end is None:
        end = date.today().isoformat()
    if not ISO_DATE.fullmatch(end):
        raise QueryError('end must be YYYY-MM-DD.')
    end_date = date.fromisoformat(end)
    if start is None:
        start = (end_date - timedelta(days=180)).isoformat()
    if not ISO_DATE.fullmatch(start):
        raise QueryError('start must be YYYY-MM-DD.')
    start_date = date.fromisoformat(start)
    if start_date > end_date:
        raise QueryError('start must not be after end.')
    if (end_date - start_date).days > MAX_WINDOW_DAYS:
        raise QueryError(f'window must not exceed {MAX_WINDOW_DAYS} days.')
    return start, end


class MarketRepository:
    """Read-only queries over stock_list / stock_day / stock_day_qfq."""

    def __init__(self, database, max_bars=MAX_BARS, max_minute_bars=MAX_MINUTE_BARS, *, environment: str):
        if not 1 <= max_bars <= 10000:
            raise ValueError('max_bars must be 1..10000.')
        if not 1 <= max_minute_bars <= 5000:
            raise ValueError('max_minute_bars must be 1..5000.')
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError('explicit market environment required')
        self.environment = environment.strip()
        self.db = database
        self.max_bars = max_bars
        self.max_minute_bars = max_minute_bars
        self._overview_lock = threading.Lock()
        self._overview_cache = {}

    def _recent_dates(self, limit=8):
        days = []
        while len(days) < limit:
            query = {} if not days else {'date': {'$lt': days[-1]}}
            row = self.db.stock_day.find_one(
                query, {'date': 1}, sort=[('date', -1)], max_time_ms=15000)
            if not row or not row.get('date'):
                break
            days.append(row['date'])
        return days

    def _day_rows(self, day):
        rows = {}
        cursor = self.db.stock_day.find(
            {'date': day}, PROJECTION, max_time_ms=30000).batch_size(2000)
        for row in cursor:
            market, code = row.get('market'), row.get('code')
            if not market or not code:
                continue
            security_id = row.get('security_id') or f'{market}:{code}'
            rows[security_id] = row
        return rows

    def _name_map(self):
        return {
            f"{row['market']}:{row['code']}": row.get('name')
            for row in self.db.stock_list.find(
                {}, {'_id': 0, 'market': 1, 'code': 1, 'name': 1}, max_time_ms=15000)
            if row.get('market') and row.get('code')
        }

    def _index_cards(self):
        cards = []
        for definition in INDEX_DEFS:
            rows = list(self.db.index_day.find(
                {'symbol': definition['symbol']}, {'_id': 0, 'date': 1, 'close': 1},
                max_time_ms=15000).sort('date', -1).limit(60))
            if not rows:
                cards.append({**definition, 'available': False, 'bars': []})
                continue
            rows.reverse()
            latest = rows[-1]
            previous = rows[-2] if len(rows) > 1 else None
            change = (latest['close'] - previous['close']) if previous else None
            change_pct = (change / previous['close'] * 100) if previous and previous['close'] else None
            cards.append({
                **definition, 'available': True, 'date': latest['date'],
                'close': round(float(latest['close']), 2),
                'change': round(change, 2) if change is not None else None,
                'change_pct': round(change_pct, 2) if change_pct is not None else None,
                'bars': [{'date': row['date'], 'close': round(float(row['close']), 2)}
                         for row in rows],
            })
        return cards

    def _build_snapshot(self):
        stock_total = self.db.stock_list.count_documents({}, maxTimeMS=15000)
        days = self._recent_dates()
        if not days:
            raise Unavailable('stock_day is empty; collect daily bars first.')
        counts = {day: self.db.stock_day.count_documents({'date': day}, maxTimeMS=15000)
                  for day in days}
        threshold = max(1, int(stock_total * 0.9))
        chosen = next((index for index, day in enumerate(days) if counts[day] >= threshold), 0)
        as_of = days[chosen]
        previous = days[chosen + 1] if chosen + 1 < len(days) else None
        previous2 = days[chosen + 2] if chosen + 2 < len(days) else None
        latest_collected = days[0]

        latest_rows = self._day_rows(as_of)
        previous_rows = self._day_rows(previous) if previous else {}
        previous2_rows = self._day_rows(previous2) if previous2 else {}
        names = self._name_map()

        rows = []
        distribution = {key: 0 for key, _ in DISTRIBUTION}
        up = down = flat = limit_up = limit_down = suspended_count = 0
        changes = []
        for security_id, row in latest_rows.items():
            market, code = row['market'], row['code']
            name = names.get(security_id) or ''
            close = float(row.get('close') or 0)
            previous_row = previous_rows.get(security_id)
            previous_close = float(previous_row.get('close') or 0) if previous_row else 0
            suspended = float(row.get('vol') or 0) < SUSPENDED_VOLUME_EPSILON
            change = change_pct = amplitude = None
            ratio = limit_ratio(market, code, name)
            is_limit_up = is_limit_down = False
            if not suspended and previous_close > 0 and close > 0:
                change = close - previous_close
                change_pct = change / previous_close * 100
                amplitude = (float(row.get('high') or 0) - float(row.get('low') or 0)) / previous_close * 100
                limit_price = round(previous_close * (1 + ratio), 2)
                floor_price = round(previous_close * (1 - ratio), 2)
                is_limit_up = close >= limit_price - 0.001
                is_limit_down = close <= floor_price + 0.001
                changes.append(change_pct)
                if is_limit_up:
                    limit_up += 1
                elif is_limit_down:
                    limit_down += 1
                if change_pct > 0:
                    up += 1
                elif change_pct < 0:
                    down += 1
                else:
                    flat += 1
                key = distribution_key(change_pct, is_limit_up, is_limit_down)
                distribution[key] += 1
            if suspended:
                suspended_count += 1
            if market == 'BJ':
                board = 'bj'
            elif code.startswith(('688', '689')):
                board = 'kcb'
            elif code.startswith(('300', '301')):
                board = 'cyb'
            elif market == 'SH':
                board = 'sh'
            else:
                board = 'sz'
            rows.append({
                'security_id': security_id, 'market': market, 'code': code,
                'name': name, 'price': round(close, 3) if close else None,
                'change': round(change, 3) if change is not None else None,
                'change_pct': round(change_pct, 2) if change_pct is not None else None,
                'amplitude': round(amplitude, 2) if amplitude is not None else None,
                'amount': float(row.get('amount') or 0),
                'vol': float(row.get('vol') or 0),
                'board': board, 'limit_up': is_limit_up, 'limit_down': is_limit_down,
                'limit_ratio': ratio, 'suspended': suspended,
                'speed': None, 'turnover': None, 'volume_ratio': None,
                'float_shares': None, 'float_mv': None, 'pe': None,
            })

        rows.sort(key=lambda item: item['security_id'])
        previous_limit_up = []
        for security_id, row in previous_rows.items():
            base = previous2_rows.get(security_id)
            if not base:
                continue
            base_close = float(base.get('close') or 0)
            prev_close = float(row.get('close') or 0)
            if base_close <= 0 or prev_close <= 0:
                continue
            name = names.get(security_id) or ''
            ratio = limit_ratio(row['market'], row['code'], name)
            limit_price = round(base_close * (1 + ratio), 2)
            if prev_close >= limit_price - 0.001:
                previous_limit_up.append(security_id)
        yesterday_returns = [
            item['change_pct'] for item in rows
            if item['security_id'] in previous_limit_up and item['change_pct'] is not None
        ]
        median_pct = statistics.median(changes) if changes else 0.0
        score = rating_score(up, down, flat, limit_up, limit_down, median_pct)
        total = len(rows)
        return {
            'as_of': as_of,
            'previous_date': previous,
            'previous2_date': previous2,
            'latest_collected': {
                'date': latest_collected,
                'bars': counts.get(latest_collected, 0),
                'ratio': round(counts.get(latest_collected, 0) / stock_total, 4) if stock_total else 0,
            },
            'coverage': {
                'stock_list': stock_total,
                'bars': len(latest_rows),
                'ratio': round(len(latest_rows) / stock_total, 4) if stock_total else 0,
                'status': 'complete' if len(latest_rows) >= threshold else 'partial',
            },
            'fallback_reason': (
                f"最新交易日 {latest_collected} 仅采集 {counts.get(latest_collected, 0)}/{stock_total} 只，"
                f"概览使用上一完整交易日 {as_of}。"
                if latest_collected != as_of else None
            ),
            'rows': rows,
            'universe': {
                'total': total, 'up': up, 'down': down, 'flat': flat,
                'suspended': suspended_count, 'traded': up + down + flat,
                'limit_up': limit_up, 'limit_down': limit_down,
                'with_previous': len(changes),
                'median_change_pct': round(median_pct, 2),
            },
            'distribution': [
                {'key': key, 'label': label, 'count': distribution[key]}
                for key, label in DISTRIBUTION
            ],
            'yesterday_limit_up': {
                'count': len(previous_limit_up),
                'sample': len(yesterday_returns),
                'average_change_pct': round(statistics.fmean(yesterday_returns), 2)
                if yesterday_returns else None,
                'up': sum(1 for value in yesterday_returns if value > 0),
                'down': sum(1 for value in yesterday_returns if value < 0),
            },
            'rating': {
                'score': score,
                'advice': rating_advice(score),
                'inputs': {
                    'up_ratio': round(up / (up + down + flat), 4) if up + down + flat else 0,
                    'median_change_pct': round(median_pct, 2),
                    'limit_up': limit_up, 'limit_down': limit_down,
                },
            },
        }

    def market_overview(self, board='all', sort='change_pct', order='desc', limit=50, offset=0):
        """Full-market breadth, headline indices and a filterable stock table."""
        board = (board or 'all').strip().lower()
        sort = (sort or 'change_pct').strip().lower()
        order = (order or 'desc').strip().lower()
        if board not in OVERVIEW_BOARDS:
            raise QueryError('board must be all, sh, sz, bj, cyb or kcb.')
        if sort not in OVERVIEW_SORTS:
            raise QueryError('sort must be change_pct, amount, price or code.')
        if order not in ('asc', 'desc'):
            raise QueryError('order must be asc or desc.')
        try:
            limit, offset = int(limit), int(offset)
        except (TypeError, ValueError):
            raise QueryError('limit and offset must be integers.')
        if not 1 <= limit <= 100:
            raise QueryError('limit must be 1..100.')
        if not 0 <= offset <= 100000:
            raise QueryError('offset must be 0..100000.')

        with self._overview_lock:
            latest = self._recent_dates(1)
            latest = latest[0] if latest else None
            latest_bars = (self.db.stock_day.count_documents({'date': latest}, maxTimeMS=15000)
                           if latest else 0)
            snapshot = self._overview_cache.get('snapshot')
            if (not snapshot
                    or snapshot['latest_collected']['date'] != latest
                    or snapshot['latest_collected']['bars'] != latest_bars):
                snapshot = self._build_snapshot()
                self._overview_cache['snapshot'] = snapshot

        rows = [row for row in snapshot['rows'] if board == 'all' or row['board'] == board]
        present = [row for row in rows if row.get(sort) is not None]
        missing = [row for row in rows if row.get(sort) is None]
        present.sort(key=lambda item: item[sort], reverse=order == 'desc')
        rows = present + missing
        for index, row in enumerate(rows, 1):
            row = dict(row)
            row['rank'] = index
            rows[index - 1] = row
        page = rows[offset:offset + limit]
        return {
            'as_of': snapshot['as_of'],
            'previous_date': snapshot['previous_date'],
            'latest_collected': snapshot['latest_collected'],
            'coverage': snapshot['coverage'],
            'fallback_reason': snapshot['fallback_reason'],
            'universe': snapshot['universe'],
            'distribution': snapshot['distribution'],
            'yesterday_limit_up': snapshot['yesterday_limit_up'],
            'rating': snapshot['rating'],
            'indices': self._index_cards(),
            'stocks': {
                'items': page, 'total': len(rows), 'limit': limit, 'offset': offset,
                'board': board, 'sort': sort, 'order': order,
            },
            'unavailable': [
                {'field': 'speed', 'label': '涨速', 'reason': '当前未采集分时快照'},
                {'field': 'turnover', 'label': '换手率', 'reason': '缺少流通股本口径'},
                {'field': 'volume_ratio', 'label': '量比', 'reason': '缺少多日分时均量'},
                {'field': 'float_shares', 'label': '流通股', 'reason': '缺少流通股本口径'},
                {'field': 'float_mv', 'label': '流通市值', 'reason': '缺少流通股本口径'},
                {'field': 'pe', 'label': '市盈率', 'reason': '缺少当前估值快照'},
            ],
            'methodology': [
                '涨跌幅 = 最新收盘 / 上一交易日收盘 - 1（stock_day 不复权价）',
                '涨停/跌停按主板 10%、创业板/科创板 20%、北交所 30%、主板 ST 5% 判定',
                '大盘评级由上涨占比、涨跌幅中位数和涨跌停差共同计算，范围 1–10',
                '概览优先使用最近覆盖 ≥90% 股票清单的完整交易日，避免把不完整采集当作全市场',
                '指数卡历史使用 Alpha300、2026-10-24 起使用 TDX 增量，数据日期可能早于个股行情',
            ],
            'units': {'price': 'CNY', 'amount': 'CNY', 'volume': '100-share lots'},
        }

    def overview(self):
        """Collection counts and per-market reference dates (explicitly sampled)."""
        reference = {}
        for market in ('SH', 'SZ', 'BJ'):
            cursor = self.db.stock_list.find(
                {'market': market}, {'code': 1}, max_time_ms=15000).sort('code', 1).limit(1)
            security = next(iter(cursor), None)
            if not security:
                reference[market] = {'security': None, 'date': None}
                continue
            bar_cursor = self.db.stock_day.find(
                {'market': market, 'code': security['code']}, {'date': 1},
                max_time_ms=15000).sort('date', -1).limit(1)
            bar = next(iter(bar_cursor), None)
            reference[market] = {
                'security': f"{market}:{security['code']}",
                'date': bar['date'] if bar else None,
            }
        return {
            'counts': {
                'stock_list': self.db.stock_list.count_documents({}, maxTimeMS=15000),
                'stock_day': self.db.stock_day.estimated_document_count(),
                'stock_day_qfq': self.db.stock_day_qfq.estimated_document_count(),
                'market_data_tasks': self.db.market_data_tasks.count_documents({}, maxTimeMS=15000),
            },
            'counts_estimated': ['stock_day', 'stock_day_qfq'],
            'reference_dates': reference,
            'reference_method': 'one stock_list reference security per market, indexed max(date)',
            'units': {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'},
        }

    def funnel_job_runs(self, kind='board', limit=20):
        """Recent board/benchmark/financial job receipts for the collection UI."""
        collections = {
            'board': ('funnel_board_data_runs', 'membership_count', '成员'),
            'benchmark': ('funnel_benchmark_runs', 'saved_count', '行情'),
            'financial': ('funnel_financial_runs', 'saved_count', '报告'),
        }
        if kind not in collections:
            raise QueryError('kind must be board, benchmark or financial.')
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            raise QueryError('limit must be an integer.')
        if not 1 <= limit <= 50:
            raise QueryError('limit must be 1..50.')
        name, count_field, count_label = collections[kind]
        items = []
        for row in self.db[name].find({}, max_time_ms=15000).sort('created_at', -1).limit(limit):
            observed = str(row.get('observed_at') or '')
            as_of = row.get('as_of_date') or (observed[:10] if observed else None)
            items.append({
                'task_id': str(row['_id']), 'kind': kind, 'status': row.get('status'),
                'as_of_date': as_of, 'source': row.get('source'),
                'count': int(row.get(count_field) or 0), 'count_label': count_label,
                'created_at': row.get('created_at'),
                'error': '；'.join(str(x) for x in (row.get('errors') or [])) or None,
            })
        return {'kind': kind, 'items': items, 'count': len(items)}

    def securities(self, query='', limit=50):
        """Search the collected reference list; empty query returns the first page."""
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            raise QueryError('limit must be an integer.')
        if not 1 <= limit <= 200:
            raise QueryError('limit must be 1..200.')
        criteria = {}
        token = (query or '').strip()[:20]
        if token:
            pattern = re.escape(token)
            criteria = {'$or': [
                {'code': {'$regex': pattern}},
                {'name': {'$regex': pattern, '$options': 'i'}},
            ]}
        rows = self.db.stock_list.find(
            criteria, {'_id': 0, 'market': 1, 'code': 1, 'name': 1},
            max_time_ms=15000).sort([('market', 1), ('code', 1)]).limit(limit)
        securities = [{'security_id': f"{row['market']}:{row['code']}",
                       'market': row['market'], 'code': row['code'],
                       'name': row.get('name')}
                      for row in rows if row.get('market') and row.get('code')]
        return {'securities': securities, 'count': len(securities), 'query': token,
                'limit': limit}

    def security_profile(self, security):
        """Brief identity card for one collected security, read-only.

        Only composes data that has already been collected: the reference list
        (name/source), the latest RAW daily bars, the canonical QFQ snapshot and
        the latest collected Sina industry board. Missing parts stay ``None``
        and are listed in ``notes``; nothing is inferred or substituted.
        """
        market, code = parse_identity(security)
        security_id = f'{market}:{code}'
        listing = self.db.stock_list.find_one(
            {'market': market, 'code': code},
            {'_id': 0, 'name': 1, 'name_decode_status': 1, 'source': 1, 'fetched_at': 1},
            max_time_ms=15000)
        if not listing:
            raise NotFound('security is not in the collected stock list.')
        notes = []
        name = listing.get('name') or None
        decode_status = listing.get('name_decode_status')
        if not name:
            notes.append('名称未采集' if decode_status in (None, 'decoded')
                         else f'名称不可用（{decode_status}）')
        elif decode_status not in (None, 'decoded'):
            notes.append(f'名称解码状态：{decode_status}')

        bars = list(self.db.stock_day.find(
            {'market': market, 'code': code},
            {'_id': 0, 'date': 1, 'close': 1, 'vol': 1, 'amount': 1, 'source': 1},
            max_time_ms=15000).sort('date', -1).limit(2))
        quote = None
        if bars:
            latest = bars[0]
            previous = bars[1] if len(bars) > 1 else None
            close = latest.get('close')
            suspended = (close is None
                         or float(latest.get('vol') or 0) <= SUSPENDED_VOLUME_EPSILON)
            change_pct = None
            if not suspended and previous and previous.get('close'):
                change_pct = round(
                    (float(close) / float(previous['close']) - 1) * 100, 2)
            quote = {
                'date': latest.get('date'),
                'close': None if close is None else float(close),
                'change_pct': change_pct,
                'amount': (None if latest.get('amount') is None
                           else float(latest['amount'])),
                'source': latest.get('source'),
                'suspended': suspended,
            }
        else:
            notes.append('日线行情未采集')

        qfq_row = self.db.stock_day_qfq_canonical.find_one(
            {'environment': self.environment, 'security_id': security_id, 'status': 'completed'},
            {'_id': 0, 'first_date': 1, 'last_date': 1, 'anchor_date': 1, 'status': 1},
            max_time_ms=15000)
        qfq = None
        if qfq_row:
            qfq = {
                'first_date': qfq_row.get('first_date'),
                'last_date': qfq_row.get('last_date'),
                'anchor_date': qfq_row.get('anchor_date'),
                'status': qfq_row.get('status'),
            }
        else:
            notes.append('前复权快照未采集')

        since = (date.today() - timedelta(days=400)).isoformat()
        industry_row = self.db.funnel_board_memberships.find_one(
            {'security_id': security_id, 'as_of_date': {'$gte': since},
             'active': True, 'board_type': 'industry'},
            {'_id': 0, 'board_name': 1, 'as_of_date': 1, 'source': 1},
            sort=[('as_of_date', -1)], max_time_ms=15000)
        industry = None
        if industry_row:
            industry = {
                'board_name': industry_row.get('board_name'),
                'as_of_date': industry_row.get('as_of_date'),
                'source': industry_row.get('source'),
            }
        else:
            notes.append('行业未采集')

        return {
            'security_id': security_id, 'market': market, 'code': code,
            'name': name, 'name_decode_status': decode_status,
            'listing': {'source': listing.get('source'),
                        'fetched_at': listing.get('fetched_at')},
            'industry': industry, 'quote': quote, 'qfq': qfq,
            'notes': notes,
            'units': {'price': 'CNY', 'amount': 'CNY'},
        }

    def _qfq_snapshot(self, market, code, start, end):
        """Pick the canonical QFQ series, then the best task snapshot.

        Canonical snapshots are maintained daily from stored RAW history, so
        they always carry the latest continuous series. Task snapshots remain
        the fallback while a canonical series has not been built yet.
        """
        canonical = self.db.stock_day_qfq_canonical.find_one(
            {"environment": self.environment, "security_id": f"{market}:{code}", "status": "completed"},
            {"_id": 0, "snapshot_id": 1, "anchor_date": 1, "first_date": 1, "last_date": 1},
            max_time_ms=15000)
        if canonical:
            return {'snapshot_id': canonical['snapshot_id'],
                    'anchor': canonical.get('anchor_date'),
                    'covered_start': canonical.get('first_date'),
                    'covered_end': canonical.get('last_date')}
        tasks = list(self.db.market_data_tasks.find(
            {'$or': [{'parameters.period': {'$exists': False}},
                     {'parameters.period': 'day'}]},
            {'_id': 1, 'parameters': 1, 'created_at': 1}, max_time_ms=15000
        ).sort('created_at', -1).limit(500))
        candidates = []
        start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
        for task in tasks:
            parameters = task.get('parameters') or {}
            covered_start = parameters.get('start_date')
            covered_end = parameters.get('end_date')
            if not covered_start or not covered_end:
                continue
            try:
                covered_start_date = date.fromisoformat(covered_start)
                covered_end_date = date.fromisoformat(covered_end)
            except ValueError:
                continue
            overlap_start = max(start_date, covered_start_date)
            overlap_end = min(end_date, covered_end_date)
            if overlap_start > overlap_end:
                continue
            candidates.append((covered_end_date >= end_date,
                               (overlap_end - overlap_start).days,
                               task, covered_start, covered_end))
        candidates.sort(key=lambda item: (item[0], item[1], item[2].get('created_at') or ''),
                        reverse=True)
        for _, _, task, covered_start, covered_end in candidates[:8]:
            item = self.db.market_data_task_items.find_one(
                {'task_id': task['_id'], 'market': market, 'code': code},
                {'qfq': 1, 'anchor': 1, 'status': 1}, max_time_ms=15000)
            if item and item.get('qfq'):
                return {'snapshot_id': task['_id'], 'anchor': item.get('anchor'),
                        'covered_start': covered_start, 'covered_end': covered_end}
        raise Unavailable(
            'No QFQ snapshot for this security; run collection before requesting qfq.')

    def universe(self):
        """All collected reference identities for explicit collection requests."""
        rows = self.db.stock_list.find(
            {'market': {'$in': ['SH', 'SZ', 'BJ']}, 'code': {'$exists': True}},
            {'_id': 0, 'market': 1, 'code': 1}, max_time_ms=15000)
        securities = sorted(f"{row['market']}:{row['code']}" for row in rows
                            if row.get('market') and row.get('code'))
        return {'securities': securities, 'count': len(securities)}

    def kline(self, security, start=None, end=None, adjust='qfq'):
        """Return at most ``max_bars`` bars, newest window, ascending by date."""
        market, code = parse_identity(security)
        adjustment = (adjust or 'qfq').strip().lower()
        if adjustment not in ADJUSTMENTS:
            raise QueryError('adjust must be raw or qfq.')
        start, end = parse_window(start, end)
        criteria = {'market': market, 'code': code, 'date': {'$gte': start, '$lte': end}}
        snapshot = None
        if adjustment == 'qfq':
            snapshot = self._qfq_snapshot(market, code, start, end)
            criteria['snapshot_id'] = snapshot['snapshot_id']
        collection = 'stock_day_qfq' if adjustment == 'qfq' else 'stock_day'
        rows = list(self.db[collection].find(
            criteria, PROJECTION, max_time_ms=20000).sort('date', -1).limit(self.max_bars + 1))
        truncated = len(rows) > self.max_bars
        rows = rows[:self.max_bars]
        rows.reverse()
        bars = []
        for row in rows:
            bar = {'date': row.get('date'), 'open': float(row.get('open', 0)),
                   'high': float(row.get('high', 0)), 'low': float(row.get('low', 0)),
                   'close': float(row.get('close', 0)), 'vol': float(row.get('vol', 0)),
                   'amount': float(row.get('amount', 0))}
            if adjustment == 'qfq':
                bar['adj'] = float(row.get('adj', 0))
            bars.append(bar)
        return {
            'security': f'{market}:{code}', 'market': market, 'code': code,
            'adjustment': adjustment, 'snapshot_id': snapshot['snapshot_id'] if snapshot else None,
            'anchor': snapshot.get('anchor') if snapshot else None,
            'snapshot_coverage': ({'start': snapshot['covered_start'],
                                   'end': snapshot['covered_end']} if snapshot else None),
            'coverage': ('raw' if snapshot is None else
                         'full' if snapshot['covered_start'] <= start and snapshot['covered_end'] >= end
                         else 'partial'),
            'start': start, 'end': end, 'rows': len(bars),
            'first_date': bars[0]['date'] if bars else None,
            'last_date': bars[-1]['date'] if bars else None,
            'truncated': truncated, 'limit': self.max_bars, 'bars': bars,
            'units': {'price': 'CNY', 'vol': '100-share lots', 'amount': 'CNY'},
        }

    # ------------------------------------------------------------------ minute
    def minutes(self, security, freq='60min', start=None, end=None):
        """Intraday bars from ``stock_min`` (ascending by ``datetime``).

        ``freq`` 只接受已采集的周期；没有数据时抛 ``Unavailable``，由 Handler
        返回 503，不以空表冒充"没有交易"。分钟线不做复权：``stock_min`` 是
        源口径原始价，前复权仅对日线快照提供。
        """
        market, code = parse_identity(security)
        if freq is None:
            freq = '60min'
        freq = str(freq).strip().lower()
        if freq not in MINUTE_FREQS:
            raise QueryError('freq must be one of: ' + ', '.join(MINUTE_FREQS) + ', day')
        start, end = parse_window(start, end)
        criteria = {'market': market, 'code': code, 'type': freq,
                    'date': {'$gte': start, '$lte': end}}
        rows = list(self.db.stock_min.find(
            criteria, MINUTE_PROJECTION, max_time_ms=20000)
            .sort('datetime', -1).limit(self.max_minute_bars + 1))
        truncated = len(rows) > self.max_minute_bars
        rows = rows[:self.max_minute_bars]
        rows.reverse()
        bars = []
        for row in rows:
            bars.append({
                'date': str(row.get('datetime') or ''),
                'open': float(row.get('open', 0)), 'high': float(row.get('high', 0)),
                'low': float(row.get('low', 0)), 'close': float(row.get('close', 0)),
                'vol': float(row.get('vol', 0)), 'amount': float(row.get('amount', 0)),
            })
        if not bars:
            raise Unavailable(
                f'no {freq} bars collected for {market}:{code} in {start}~{end}')
        units = rows[-1].get('units') or {}
        return {
            'security': f'{market}:{code}', 'market': market, 'code': code,
            'freq': freq, 'adjustment': 'raw',
            'snapshot_id': None, 'anchor': None, 'snapshot_coverage': None,
            'coverage': 'raw', 'start': start, 'end': end, 'rows': len(bars),
            'first_date': bars[0]['date'], 'last_date': bars[-1]['date'],
            'truncated': truncated, 'limit': self.max_minute_bars, 'bars': bars,
            'units': {'price': units.get('price', 'CNY'),
                      'vol': units.get('vol', 'shares'),
                      'amount': units.get('amount', 'CNY')},
        }
