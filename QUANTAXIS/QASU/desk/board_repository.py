"""Bounded, read-only board (industry/concept) queries for the desk UI.

The repository reads only the collections written by the funnel board jobs:
``funnel_board_definitions``/``funnel_board_memberships`` (definitions and
as-of members) plus ``board_flow_snapshots`` (Sina board fund flow). It never
writes, never creates indexes and never substitutes another data source when a
board has no members or no flow: those fields stay ``None`` with an explicit
``unavailable`` status.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .market_repository import (SUSPENDED_VOLUME_EPSILON, NotFound,
                                QueryError, Unavailable, parse_identity)

SHANGHAI = ZoneInfo('Asia/Shanghai')

BOARD_TYPES = ('all', 'industry', 'concept')
BOARD_SORTS = ('net_inflow', 'pct_change', 'amount', 'score', 'members',
               'streak', 'name')
MEMBER_SORTS = ('code', 'change_pct', 'close', 'amount')
BOARD_ID = re.compile(r'^[A-Za-z0-9_]+:[A-Za-z0-9_]+$')
BOARD_CODE = re.compile(r'^[A-Za-z0-9_]{1,40}$')
ISO_DATE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
MAX_BOARD_LIMIT = 200
MAX_MEMBER_LIMIT = 100
MAX_QUERY_TEXT = 20
MAX_DATES = 30
QUOTE_LOOKBACK_DAYS = 30
FRESHNESS_DEADLINE = time(16, 30)

FLOW_FIELDS = {
    'pct_change': None,
    'net_inflow': None,
    'net_inflow_ratio_pct': None,
    'amount': None,
    'flow_score': None,
    'trade_date': None,
    'trade_date_source': None,
    'coverage_ratio': None,
    'provider': None,
    'flow_status': 'unavailable',
    'source_quality': None,
}

SORT_FIELDS = {
    'net_inflow': 'net_inflow',
    'pct_change': 'pct_change',
    'amount': 'amount',
    'score': 'flow_score',
    'members': 'member_count',
    'streak': 'streak',
    'name': 'board_name',
}

UNITS = {'net_inflow': 'CNY', 'amount': 'CNY',
         'pct_change': '%', 'net_inflow_ratio_pct': '%'}


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def expected_snapshot_date(*, today: str, now: time, is_trading_day: bool,
                           previous_trading_day: str | None) -> str | None:
    """Latest board snapshot date that should exist at ``now``.

    A trading day's board job runs at 16:20; the 16:30 deadline keeps the page
    from flagging today's data as missing while the job is still running.
    """
    if is_trading_day and now >= FRESHNESS_DEADLINE:
        return today
    return previous_trading_day


def sort_member_rows(items: list[dict[str, Any]], sort: str = 'code',
                     order: str = 'asc') -> list[dict[str, Any]]:
    """Sort member rows by identity or latest quote; missing quotes last."""
    if sort == 'code':
        present = [item for item in items if item.get('code')]
        missing = [item for item in items if not item.get('code')]
        present.sort(key=lambda item: str(item['code']), reverse=(order == 'desc'))
        return present + missing

    def value(item: dict[str, Any]) -> float | None:
        quote = item.get('quote')
        return None if not quote else quote.get(sort)

    present = [item for item in items if value(item) is not None]
    missing = [item for item in items if value(item) is None]
    present.sort(key=value, reverse=(order == 'desc'))
    return present + missing


def history_status(values: list[float | None]) -> str:
    """Classify a board flow history as drawable, repeated or insufficient.

    Sina returns identical industry-board flow values across collection days for
    part of the universe; such a series must not be drawn as a daily trend.
    """
    numbers = [float(value) for value in values if value is not None]
    if len(numbers) < 2:
        return 'unavailable'
    if len(set(numbers)) <= 1:
        return 'repeated'
    return 'available'


def compute_streak(series: dict[str, float | None],
                   dates: list[str]) -> tuple[int | None, str]:
    """Consecutive positive net-inflow days ending at the latest snapshot.

    ``dates`` must be ascending and contain every collected snapshot date; a
    missing date for the board breaks the streak instead of being skipped.
    Repeated (source-frozen) series return ``None`` rather than a fake streak.
    """
    status = history_status([series.get(day) for day in dates if day in series])
    if status != 'available':
        return None, status
    if not dates or dates[-1] not in series:
        return None, 'unavailable'
    streak = 0
    for day in reversed(dates):
        if day not in series or series[day] is None:
            break
        if float(series[day]) > 0:
            streak += 1
        else:
            break
    return streak, 'available'


def merge_board_rows(definitions: list[dict[str, Any]],
                     membership_counts: dict[str, int],
                     flows: dict[str, dict[str, Any]], *,
                     board_type: str = 'all', search: str = '',
                     sort: str = 'net_inflow', order: str = 'desc',
                     has_flow: bool = False,
                     has_members: bool = False,
                     streaks: dict[str, tuple[int | None, str]] | None = None
                     ) -> list[dict[str, Any]]:
    """Merge definitions, member counts and flow rows keyed by ``board_code``.

    Board *names* are not unique (legacy industry categories share a name), so
    every join uses the Sina ``board_code``/``board_id``. Rows without members
    or flow keep explicit ``unavailable`` statuses instead of being dropped or
    filled from another source.
    """
    streaks = streaks or {}
    rows: dict[str, dict[str, Any]] = {}
    for definition in definitions:
        code = str(definition.get('board_code') or '')
        if not code:
            continue
        rows[code] = {
            'board_id': str(definition.get('board_id') or f'sina:{code}'),
            'board_name': str(definition.get('board_name') or ''),
            'board_type': str(definition.get('board_type') or ''),
            'board_code': code,
            'member_count': 0,
            'members_status': 'unavailable',
            'streak': None,
            'streak_status': 'unavailable',
            **FLOW_FIELDS,
        }
    for board_id, count in membership_counts.items():
        code = str(board_id).split(':', 1)[-1]
        row = rows.get(code)
        if row is None:
            row = rows[code] = {
                'board_id': str(board_id), 'board_code': code,
                'board_name': '', 'board_type': '',
                'member_count': 0, 'members_status': 'unavailable',
                'streak': None, 'streak_status': 'unavailable',
                **FLOW_FIELDS,
            }
        row['member_count'] = int(count)
        row['members_status'] = 'available' if int(count) > 0 else 'unavailable'
    for raw_code, flow in flows.items():
        code = str(raw_code or '')
        if not code:
            continue
        row = rows.get(code)
        if row is None:
            row = rows[code] = {
                'board_id': f'sina:{code}', 'board_code': code,
                'board_name': str(flow.get('board_name') or ''),
                'board_type': str(flow.get('board_type') or ''),
                'member_count': 0, 'members_status': 'unavailable',
                'streak': None, 'streak_status': 'unavailable',
                **FLOW_FIELDS,
            }
        row.update({
            'pct_change': _number(flow.get('pct_change')),
            'net_inflow': _number(flow.get('real_main_flow')),
            'net_inflow_ratio_pct': _number(flow.get('real_main_flow_ratio')),
            'amount': _number(flow.get('amount')),
            'flow_score': _number(flow.get('board_flow_score')),
            'trade_date': flow.get('trade_date'),
            'trade_date_source': flow.get('trade_date_source'),
            'coverage_ratio': _number(flow.get('coverage_ratio')),
            'provider': flow.get('provider'),
            'flow_status': ('available' if flow.get('real_main_flow') is not None
                            else 'unavailable'),
            'source_quality': flow.get('source_quality'),
        })
    for code, row in rows.items():
        streak, status = streaks.get(code, (None, 'unavailable'))
        row['streak'] = streak
        row['streak_status'] = status

    result = [row for row in rows.values() if row['board_name']]
    if board_type != 'all':
        result = [row for row in result if row['board_type'] == board_type]
    if search:
        needle = search.lower()
        result = [row for row in result
                  if needle in row['board_name'].lower()
                  or needle in row['board_code'].lower()]
    if has_flow:
        result = [row for row in result if row['flow_status'] == 'available']
    if has_members:
        result = [row for row in result if row['members_status'] == 'available']

    field = SORT_FIELDS[sort]
    if sort == 'name':
        result.sort(key=lambda row: row['board_name'], reverse=(order == 'desc'))
        return result
    present = [row for row in result if row.get(field) is not None]
    missing = [row for row in result if row.get(field) is None]
    present.sort(key=lambda row: row[field], reverse=(order == 'desc'))
    return present + missing


class BoardRepository:
    def __init__(self, database: Any, *, environment: str):
        if database.name != 'quantaxis':
            raise ValueError('board read model must use the configured quantaxis database')
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError('explicit board environment required')
        self.environment = environment.strip()
        self.db = database

    # ---------------------------------------------------------------- public
    def boards(self, board_type: str = 'all', as_of_date: str | None = None,
               query: str = '', sort: str = 'net_inflow', order: str = 'desc',
               limit: str | int = 50, offset: str | int = 0,
               has_flow: str = '0', has_members: str = '0') -> dict[str, Any]:
        board_type = self._board_type(board_type)
        sort = self._choice(sort, 'sort', BOARD_SORTS, 'net_inflow')
        order = self._choice(order, 'order', ('asc', 'desc'), 'desc')
        search = self._query_text(query)
        limit = self._integer(limit, 'limit', 1, MAX_BOARD_LIMIT)
        offset = self._integer(offset, 'offset', 0, 1_000_000)
        only_flow = self._flag(has_flow, 'has_flow')
        only_members = self._flag(has_members, 'has_members')

        as_of, run, flow_run = self._snapshot(as_of_date)
        latest = self._latest_date()
        definitions = list(self.db.funnel_board_definitions.find(
            {'active': {'$ne': False}},
            {'_id': 0, 'board_id': 1, 'board_name': 1, 'board_type': 1,
             'board_code': 1},
            max_time_ms=15000))
        counts = {
            str(row['_id']): int(row['n'])
            for row in self.db.funnel_board_memberships.aggregate(
                [{'$match': {'as_of_date': as_of, 'active': {'$ne': False}}},
                 {'$group': {'_id': '$board_id', 'n': {'$sum': 1}}}],
                maxTimeMS=30000)
        }
        flow_query: dict[str, Any] = {
            'source': 'sina', 'as_of_date': as_of, 'active': {'$ne': False}}
        if flow_run is not None:
            flow_query['run_id'] = flow_run['_id']
        flows = {
            str(row.get('board_code') or ''): row
            for row in self.db.board_flow_snapshots.find(
                flow_query,
                {'_id': 0, 'board_code': 1, 'board_name': 1, 'board_type': 1,
                 'pct_change': 1, 'real_main_flow': 1,
                 'real_main_flow_ratio': 1, 'amount': 1, 'board_flow_score': 1,
                 'trade_date': 1, 'trade_date_source': 1, 'coverage_ratio': 1,
                 'provider': 1, 'source_quality': 1},
                max_time_ms=30000)
            if row.get('board_code')
        }
        streak_dates = sorted(self._dates())
        streaks = self._streak_map(streak_dates)
        rows = merge_board_rows(definitions, counts, flows, board_type=board_type,
                                search=search, sort=sort, order=order,
                                has_flow=only_flow, has_members=only_members,
                                streaks=streaks)
        total = len(rows)
        page = rows[offset:offset + limit]
        stats = {
            'advancing': sum(1 for row in rows
                             if row['pct_change'] is not None and row['pct_change'] > 0),
            'declining': sum(1 for row in rows
                             if row['pct_change'] is not None and row['pct_change'] < 0),
            'flat': sum(1 for row in rows if row['pct_change'] == 0),
            'without_flow': sum(1 for row in rows
                                if row['flow_status'] == 'unavailable'),
            'without_members': sum(1 for row in rows
                                   if row['members_status'] == 'unavailable'),
            'repeated_streak': sum(1 for row in rows
                                   if row['streak_status'] == 'repeated'),
        }
        notes = [
            '板块清单为已采集的最新定义；成员与资金流为所选采集日快照。',
            '资金流为新浪板块口径，不是交易所主力资金真值；新浪未提供交易日，以快照日为准。',
            '资金流评分 = 50 + clamp(净流入/亿元 × 2.5, ±25)，范围为 25–75。',
        ]
        if stats['without_members']:
            notes.append(f"{stats['without_members']} 个板块无成员快照，成分股显示“未采集”。")
        if stats['without_flow']:
            notes.append(f"{stats['without_flow']} 个板块无资金流快照，相关字段显示“—”。")
        if stats['repeated_streak']:
            notes.append(
                f"{stats['repeated_streak']} 个板块在已采集快照中资金流值重复（来源停滞），"
                "连续净流入与历史趋势不可用。")
        if flow_run is None:
            notes.append(f'{as_of} 无完成的板块资金流采集，资金流字段不可用。')
        return {
            'as_of_date': as_of,
            'observed_at': run.get('observed_at'),
            'dates': self._dates(),
            'snapshot': {
                **self._snapshot_payload(as_of, run, flow_run, latest),
                'defined_boards': len(definitions),
                'industry_boards': sum(1 for row in definitions
                                       if row.get('board_type') == 'industry'),
                'concept_boards': sum(1 for row in definitions
                                      if row.get('board_type') == 'concept'),
                'with_members': sum(1 for count in counts.values() if count > 0),
                'with_flow': len(flows),
                'stats': stats,
            },
            'items': page,
            'total': total,
            'limit': limit,
            'offset': offset,
            'units': UNITS,
            'notes': notes,
        }

    def members(self, board_id: str = '', as_of_date: str | None = None,
                query: str = '', limit: str | int = 50,
                offset: str | int = 0, board_code: str = '',
                sort: str = 'code', order: str = 'asc') -> dict[str, Any]:
        board_id = str(board_id or '').strip()
        board_code = str(board_code or '').strip()
        sort = self._choice(sort, 'sort', MEMBER_SORTS, 'code')
        order = self._choice(order, 'order', ('asc', 'desc'), 'asc')
        search = self._query_text(query)
        limit = self._integer(limit, 'limit', 1, MAX_MEMBER_LIMIT)
        offset = self._integer(offset, 'offset', 0, 1_000_000)

        definition = self._definition(board_id, board_code)
        resolved_id = str(definition.get('board_id') or board_id or
                          f"sina:{definition.get('board_code')}")
        as_of, run, flow_run = self._snapshot(as_of_date)
        latest = self._latest_date()
        rows = list(self.db.funnel_board_memberships.find(
            {'board_id': resolved_id, 'as_of_date': as_of,
             'active': {'$ne': False}},
            {'_id': 0, 'security_id': 1, 'code': 1, 'exchange': 1,
             'source': 1, 'source_quality': 1},
            max_time_ms=15000).sort('security_id', 1))
        names = self._names(rows)
        items = []
        for row in rows:
            market = str(row.get('exchange') or '')
            code = str(row.get('code') or '')
            security_id = str(row.get('security_id') or f'{market}:{code}')
            name = names.get((market, code))
            items.append({'security_id': security_id, 'market': market, 'code': code,
                          'name': name, 'quote': None, 'industry': None})
        if search:
            needle = search.lower()
            items = [item for item in items
                     if needle in item['code'].lower()
                     or (item['name'] and needle in item['name'].lower())]
        quotes = self._quotes(items, as_of)
        industries = self._industries([item['security_id'] for item in items], as_of)
        for item in items:
            item['quote'] = quotes.get((item['market'], item['code']))
            item['industry'] = industries.get(item['security_id'])
        items = sort_member_rows(items, sort=sort, order=order)
        total = len(items)
        page = items[offset:offset + limit]

        flow = self._board_flow(definition, as_of, flow_run)
        missing_names = sum(1 for item in page if not item['name'])
        missing_quotes = sum(1 for item in page if item['quote'] is None)
        missing_industry = sum(1 for item in page if item['industry'] is None)
        notes = []
        if not rows:
            notes.append(f'{as_of} 该板块没有成员快照（来源返回空），不推断历史成员。')
        if missing_names:
            notes.append(f'当前页 {missing_names} 只证券不在已采集清单，名称显示未采集。')
        if missing_quotes:
            notes.append(f'当前页 {missing_quotes} 只证券近 {QUOTE_LOOKBACK_DAYS} 天无日线行情。')
        if missing_industry:
            notes.append(f'当前页 {missing_industry} 只证券无已采集行业。')
        if definition.get('board_type') == 'concept':
            notes.append('概念板块只用于展示与资金流参考，不参与漏斗的行业周期分类。')
        flow_metrics = self._flow_metrics(flow)
        if flow_metrics['flow_status'] == 'unavailable':
            notes.append(f'{as_of} 该板块无资金流快照。')
        return {
            'board': {
                'board_id': resolved_id,
                'board_name': definition.get('board_name'),
                'board_type': definition.get('board_type'),
                'board_code': definition.get('board_code'),
                'source': definition.get('source'),
                'member_count': len(rows),
                'members_status': 'available' if rows else 'unavailable',
                'members_source_quality': (rows[0].get('source_quality')
                                           if rows else None),
                **flow_metrics,
            },
            'as_of_date': as_of,
            'snapshot': {
                **self._snapshot_payload(as_of, run, flow_run, latest),
                'dates': self._dates(),
            },
            'members_status': 'available' if rows else 'unavailable',
            'items': page,
            'total': total,
            'limit': limit,
            'offset': offset,
            'notes': notes,
        }

    def flow_history(self, board_id: str = '', board_code: str = '',
                     days: str | int = 30) -> dict[str, Any]:
        board_id = str(board_id or '').strip()
        board_code = str(board_code or '').strip()
        days = self._integer(days, 'days', 5, 120)
        definition = self._definition(board_id, board_code)
        code = str(definition.get('board_code') or '')
        docs = list(self.db.board_flow_snapshots.find(
            {'board_code': code, 'source': 'sina', 'active': {'$ne': False}},
            {'_id': 0, 'as_of_date': 1, 'real_main_flow': 1, 'pct_change': 1,
             'board_flow_score': 1, 'source_quality': 1},
            max_time_ms=15000).sort('as_of_date', 1))
        docs = docs[-days:]
        points = [{
            'date': str(row.get('as_of_date')),
            'net_inflow': _number(row.get('real_main_flow')),
            'pct_change': _number(row.get('pct_change')),
            'flow_score': _number(row.get('board_flow_score')),
            'source_quality': row.get('source_quality'),
        } for row in docs]
        values = [point['net_inflow'] for point in points]
        status = history_status(values)
        all_dates = sorted(self._dates())
        series = {point['date']: point['net_inflow'] for point in points}
        window = [day for day in all_dates if points and day >= points[0]['date']]
        if window and window[-1] not in series:
            streak, streak_status = None, 'unavailable'
        else:
            streak, streak_status = compute_streak(
                series, window or [point['date'] for point in points])
        reason = None
        if status == 'unavailable':
            reason = f'该板块只有 {len(points)} 个资金流快照，少于 2 个，无法形成历史。'
        elif status == 'repeated':
            reason = (f'来源在 {len(points)} 个快照中返回相同的资金流值，'
                      '历史趋势不可用；请以单日快照为准。')
        latest = points[-1] if points else None
        summary = {
            'latest': latest,
            'max_inflow': max((point['net_inflow'] for point in points
                               if point['net_inflow'] is not None), default=None),
            'min_inflow': min((point['net_inflow'] for point in points
                               if point['net_inflow'] is not None), default=None),
            'net_inflow_sum': (sum(point['net_inflow'] for point in points
                                   if point['net_inflow'] is not None)
                               if status == 'available' else None),
        }
        notes = ['按已采集的板块快照日展示，缺失日不插值。']
        if status == 'repeated':
            notes.append('该板块的历史资金流为来源重复值，线条会误导，已停止绘制。')
        if window and len(points) < len(window):
            notes.append(f'区间内有 {len(window) - len(points)} 个采集日缺少该板块资金流。')
        return {
            'board': {
                'board_id': str(definition.get('board_id') or board_id),
                'board_name': definition.get('board_name'),
                'board_type': definition.get('board_type'),
                'board_code': code,
                'source': definition.get('source'),
            },
            'days': days,
            'status': status,
            'reason': reason,
            'streak': streak,
            'streak_status': streak_status,
            'observations': len(points),
            'distinct_values': len({value for value in values if value is not None}),
            'points': points,
            'summary': summary,
            'notes': notes,
            'units': {'net_inflow': 'CNY', 'pct_change': '%'},
        }

    def security_boards(self, security: str = '',
                        as_of_date: str | None = None) -> dict[str, Any]:
        market, code = parse_identity(security)
        security_id = f'{market}:{code}'
        as_of, run, flow_run = self._snapshot(as_of_date)
        rows = list(self.db.funnel_board_memberships.find(
            {'as_of_date': as_of, 'security_id': security_id,
             'active': {'$ne': False}},
            {'_id': 0, 'board_id': 1, 'board_name': 1, 'board_type': 1},
            max_time_ms=15000).sort([('board_type', 1), ('board_id', 1)]))
        board_ids = [str(row.get('board_id') or '') for row in rows
                     if row.get('board_id')]
        definitions = {
            str(item['board_id']): item
            for item in self.db.funnel_board_definitions.find(
                {'_id': {'$in': board_ids}},
                {'_id': 0, 'board_id': 1, 'board_name': 1, 'board_type': 1,
                 'board_code': 1, 'source': 1},
                max_time_ms=15000)
        }
        counts = {
            str(row['_id']): int(row['n'])
            for row in self.db.funnel_board_memberships.aggregate(
                [{'$match': {'as_of_date': as_of, 'board_id': {'$in': board_ids},
                             'active': {'$ne': False}}},
                 {'$group': {'_id': '$board_id', 'n': {'$sum': 1}}}],
                maxTimeMS=15000)
        }
        codes = [str(item.get('board_code') or '')
                 for item in definitions.values() if item.get('board_code')]
        flows: dict[str, dict[str, Any]] = {}
        if codes:
            flow_query: dict[str, Any] = {
                'source': 'sina', 'as_of_date': as_of,
                'board_code': {'$in': codes}, 'active': {'$ne': False}}
            if flow_run is not None:
                flow_query['run_id'] = flow_run['_id']
            flows = {
                str(row.get('board_code')): row
                for row in self.db.board_flow_snapshots.find(
                    flow_query,
                    {'_id': 0, 'board_code': 1, 'pct_change': 1, 'real_main_flow': 1,
                     'real_main_flow_ratio': 1, 'amount': 1,
                     'board_flow_score': 1, 'trade_date': 1,
                     'trade_date_source': 1, 'coverage_ratio': 1,
                     'provider': 1, 'source_quality': 1},
                    max_time_ms=15000)
            }
        items = []
        for board_id in board_ids:
            definition = definitions.get(board_id)
            if definition is None:
                continue
            flow = flows.get(str(definition.get('board_code') or ''))
            count = counts.get(board_id, 0)
            items.append({
                'board_id': board_id,
                'board_name': definition.get('board_name'),
                'board_type': definition.get('board_type'),
                'board_code': definition.get('board_code'),
                'member_count': count,
                'members_status': 'available' if count > 0 else 'unavailable',
                **self._flow_metrics(flow),
            })
        industry = sorted(
            (item for item in items if item['board_type'] == 'industry'),
            key=lambda item: (item['member_count'], str(item['board_name'])))
        concept = [item for item in items if item['board_type'] == 'concept']
        concept.sort(key=lambda item: (item['net_inflow'] is None,
                                       -(item['net_inflow'] or 0.0),
                                       str(item['board_name'])))
        notes = []
        if not rows:
            notes.append(f'{as_of} 该证券没有板块成员记录，可能是来源未采集或已移出成分。')
        if rows and not industry:
            notes.append('未匹配到已采集的行业板块。')
        missing_flow = sum(1 for item in items if item['flow_status'] == 'unavailable')
        if missing_flow:
            notes.append(f'{missing_flow} 个所属板块无资金流快照。')
        missing_members = sum(1 for item in items
                              if item['members_status'] == 'unavailable')
        if missing_members:
            notes.append(f'{missing_members} 个所属板块无成员数快照。')
        return {
            'security_id': security_id,
            'as_of_date': as_of,
            'snapshot': {
                **self._snapshot_payload(as_of, run, flow_run, self._latest_date()),
                'dates': self._dates(),
            },
            'industry': industry,
            'concept': concept,
            'total': len(items),
            'notes': notes,
        }

    # --------------------------------------------------------------- helpers
    def _streak_map(self, dates: list[str]) -> dict[str, tuple[int | None, str]]:
        if len(dates) < 2:
            return {}
        rows = self.db.board_flow_snapshots.find(
            {'source': 'sina', 'as_of_date': {'$gte': dates[0]},
             'active': {'$ne': False}},
            {'_id': 0, 'board_code': 1, 'as_of_date': 1, 'real_main_flow': 1},
            max_time_ms=30000)
        series: dict[str, dict[str, float | None]] = {}
        for row in rows:
            code = str(row.get('board_code') or '')
            if not code:
                continue
            series.setdefault(code, {})[str(row.get('as_of_date'))] = _number(
                row.get('real_main_flow'))
        return {code: compute_streak(values, dates)
                for code, values in series.items()}
    def _definition(self, board_id: str,
                    board_code: str) -> dict[str, Any]:
        if board_id:
            if not BOARD_ID.fullmatch(board_id):
                raise QueryError('board_id must look like sina:hangye_ZG87.')
            query: dict[str, Any] = {'_id': board_id}
        elif board_code:
            if not BOARD_CODE.fullmatch(board_code):
                raise QueryError('board_code must look like hangye_ZG87.')
            query = {'board_code': board_code}
        else:
            raise QueryError('board_id or board_code is required.')
        definition = self.db.funnel_board_definitions.find_one(
            query,
            {'_id': 0, 'board_id': 1, 'board_name': 1, 'board_type': 1,
             'board_code': 1, 'source': 1},
            max_time_ms=15000)
        if definition is None:
            raise NotFound('board is not in the collected board definitions.')
        return definition

    def _snapshot(self, as_of_date: str | None) -> tuple[str, dict[str, Any],
                                                         dict[str, Any] | None]:
        query: dict[str, Any] = {'status': 'completed'}
        if as_of_date:
            value = str(as_of_date).strip()
            if not ISO_DATE.fullmatch(value):
                raise QueryError('as_of_date must look like 2026-12-03.')
            query['as_of_date'] = value
        run = self.db.funnel_board_data_runs.find_one(
            query, {'_id': 1, 'as_of_date': 1, 'observed_at': 1,
                    'source_quality': 1},
            sort=[('created_at', -1)], max_time_ms=15000)
        if run is None:
            if as_of_date:
                raise NotFound(f'no completed board snapshot for {as_of_date}.')
            raise Unavailable('no completed board snapshot has been collected.')
        as_of = str(run['as_of_date'])
        flow_run = self.db.board_flow_runs.find_one(
            {'source': 'sina', 'as_of_date': as_of, 'status': 'completed'},
            {'_id': 1, 'as_of_date': 1, 'source_quality': 1},
            sort=[('created_at', -1)], max_time_ms=15000)
        return as_of, run, flow_run

    def _snapshot_payload(self, as_of: str, run: dict[str, Any],
                          flow_run: dict[str, Any] | None,
                          latest: str | None) -> dict[str, Any]:
        return {
            'as_of_date': as_of,
            'source': 'sina',
            'observed_at': run.get('observed_at'),
            'run_id': str(run['_id']) if run.get('_id') else None,
            'source_quality': run.get('source_quality'),
            'latest_as_of_date': latest,
            'is_latest': as_of == latest,
            'flow_run_id': str(flow_run['_id']) if flow_run else None,
            'flow_as_of_date': flow_run.get('as_of_date') if flow_run else None,
            'flow_source_quality': (flow_run.get('source_quality')
                                    if flow_run else None),
            'flow_available': flow_run is not None,
            'freshness': self._freshness(as_of),
        }

    def _freshness(self, as_of: str) -> dict[str, Any] | None:
        now = datetime.now(SHANGHAI)
        today = now.date().isoformat()
        coverage = self.db.trading_calendar_days.find_one(
            {'environment': self.environment, 'market': 'SH', 'is_trading_day': True},
            {'_id': 0, 'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        if not coverage:
            return None
        calendar_max = str(coverage.get('date'))
        if today > calendar_max:
            return None
        today_row = self.db.trading_calendar_days.find_one(
            {'environment': self.environment, 'market': 'SH', 'date': today,
             'is_trading_day': True},
            {'_id': 0, 'date': 1}, max_time_ms=15000)
        previous = self.db.trading_calendar_days.find_one(
            {'environment': self.environment, 'market': 'SH', 'is_trading_day': True,
             'date': {'$lt': today}},
            {'_id': 0, 'date': 1}, sort=[('date', -1)], max_time_ms=15000)
        expected = expected_snapshot_date(
            today=today, now=now.time(), is_trading_day=today_row is not None,
            previous_trading_day=(str(previous.get('date')) if previous else None))
        if expected is None:
            return None
        return {
            'expected_as_of': expected,
            'is_fresh': as_of >= expected,
            'today': today,
            'is_trading_day': today_row is not None,
            'checked_at': now.isoformat(timespec='seconds'),
            'schedule': '工作日 16:20 采集，16:30 后判定当日数据是否到位',
            'calendar_max_date': calendar_max,
        }

    def _latest_date(self) -> str | None:
        row = self.db.funnel_board_data_runs.find_one(
            {'status': 'completed'}, {'_id': 0, 'as_of_date': 1},
            sort=[('as_of_date', -1)], max_time_ms=15000)
        return str(row['as_of_date']) if row else None

    def _dates(self) -> list[str]:
        values = self.db.funnel_board_data_runs.distinct(
            'as_of_date', {'status': 'completed'})
        return sorted((str(value) for value in values if value), reverse=True)[:MAX_DATES]

    def _names(self, rows: list[dict[str, Any]]) -> dict[tuple[str, str], str | None]:
        markets = sorted({str(row.get('exchange') or '') for row in rows} - {''})
        codes = sorted({str(row.get('code') or '') for row in rows} - {''})
        if not markets or not codes:
            return {}
        names: dict[tuple[str, str], str | None] = {}
        for item in self.db.stock_list.find(
                {'market': {'$in': markets}, 'code': {'$in': codes}},
                {'_id': 0, 'market': 1, 'code': 1, 'name': 1},
                max_time_ms=15000):
            names[(str(item.get('market')), str(item.get('code')))] = item.get('name')
        return names

    def _quotes(self, items: list[dict[str, Any]],
                as_of: str) -> dict[tuple[str, str], dict[str, Any]]:
        markets = sorted({item['market'] for item in items} - {''})
        codes = sorted({item['code'] for item in items} - {''})
        if not markets or not codes:
            return {}
        start = (date.fromisoformat(as_of)
                 - timedelta(days=QUOTE_LOOKBACK_DAYS)).isoformat()
        latest: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for bar in self.db.stock_day.find(
                {'market': {'$in': markets}, 'code': {'$in': codes},
                 'date': {'$gte': start, '$lte': as_of}},
                {'_id': 0, 'market': 1, 'code': 1, 'date': 1, 'close': 1,
                 'vol': 1, 'amount': 1, 'source': 1},
                max_time_ms=30000).sort([('market', 1), ('code', 1), ('date', -1)]):
            key = (str(bar.get('market')), str(bar.get('code')))
            bars = latest.setdefault(key, [])
            if len(bars) < 2:
                bars.append(bar)
        result: dict[tuple[str, str], dict[str, Any]] = {}
        for key, bars in latest.items():
            if not bars:
                continue
            newest = bars[0]
            previous = bars[1] if len(bars) > 1 else None
            close = newest.get('close')
            suspended = (close is None
                         or float(newest.get('vol') or 0) <= SUSPENDED_VOLUME_EPSILON)
            change_pct = None
            if not suspended and previous and previous.get('close'):
                change_pct = round(
                    (float(close) / float(previous['close']) - 1) * 100, 2)
            result[key] = {
                'date': newest.get('date'),
                'close': None if close is None else float(close),
                'change_pct': change_pct,
                'amount': (None if newest.get('amount') is None
                           else float(newest['amount'])),
                'suspended': suspended,
                'source': newest.get('source'),
            }
        return result

    def _industries(self, security_ids: list[str],
                    as_of: str) -> dict[str, dict[str, Any]]:
        if not security_ids:
            return {}
        counts = {
            str(row['_id']): int(row['n'])
            for row in self.db.funnel_board_memberships.aggregate(
                [{'$match': {'as_of_date': as_of, 'active': {'$ne': False},
                             'board_type': 'industry'}},
                 {'$group': {'_id': '$board_id', 'n': {'$sum': 1}}}],
                maxTimeMS=30000)
        }
        best: dict[str, tuple[int, str, str]] = {}
        for row in self.db.funnel_board_memberships.find(
                {'as_of_date': as_of, 'security_id': {'$in': security_ids},
                 'board_type': 'industry', 'active': {'$ne': False}},
                {'_id': 0, 'security_id': 1, 'board_id': 1, 'board_name': 1},
                max_time_ms=15000):
            security_id = str(row.get('security_id') or '')
            board_id = str(row.get('board_id') or '')
            if not security_id or not board_id:
                continue
            key = (counts.get(board_id, 1_000_000), board_id,
                   str(row.get('board_name') or ''))
            current = best.get(security_id)
            if current is None or key < current:
                best[security_id] = key
        return {security_id: {'board_id': value[1], 'board_name': value[2]}
                for security_id, value in best.items()}

    def _board_flow(self, definition: dict[str, Any], as_of: str,
                    flow_run: dict[str, Any] | None) -> dict[str, Any] | None:
        query: dict[str, Any] = {
            'source': 'sina', 'as_of_date': as_of,
            'board_code': str(definition.get('board_code') or ''),
            'active': {'$ne': False}}
        if flow_run is not None:
            query['run_id'] = flow_run['_id']
        return self.db.board_flow_snapshots.find_one(
            query,
            {'_id': 0, 'pct_change': 1, 'real_main_flow': 1,
             'real_main_flow_ratio': 1, 'amount': 1, 'board_flow_score': 1,
             'trade_date': 1, 'trade_date_source': 1, 'coverage_ratio': 1,
             'provider': 1, 'source_quality': 1},
            max_time_ms=15000)

    @staticmethod
    def _flow_metrics(flow: dict[str, Any] | None) -> dict[str, Any]:
        if flow is None:
            return {**FLOW_FIELDS, 'flow_status': 'unavailable'}
        return {
            'pct_change': _number(flow.get('pct_change')),
            'net_inflow': _number(flow.get('real_main_flow')),
            'net_inflow_ratio_pct': _number(flow.get('real_main_flow_ratio')),
            'amount': _number(flow.get('amount')),
            'flow_score': _number(flow.get('board_flow_score')),
            'trade_date': flow.get('trade_date'),
            'trade_date_source': flow.get('trade_date_source'),
            'coverage_ratio': _number(flow.get('coverage_ratio')),
            'provider': flow.get('provider'),
            'flow_status': ('available' if flow.get('real_main_flow') is not None
                            else 'unavailable'),
            'source_quality': flow.get('source_quality'),
        }

    @staticmethod
    def _board_type(value: str | None) -> str:
        text = str(value or 'all').strip().lower()
        if text not in BOARD_TYPES:
            raise QueryError('board_type must be all, industry or concept.')
        return text

    @staticmethod
    def _choice(value: str | None, label: str, choices: tuple[str, ...],
                default: str) -> str:
        text = str(value or default).strip().lower()
        if text not in choices:
            raise QueryError(f'{label} must be {", ".join(choices)}.')
        return text

    @staticmethod
    def _query_text(value: str | None) -> str:
        text = str(value or '').strip()
        if len(text) > MAX_QUERY_TEXT:
            raise QueryError(f'query must be at most {MAX_QUERY_TEXT} characters.')
        return text

    @staticmethod
    def _flag(value: str | None, label: str) -> bool:
        text = str(value if value is not None else '0').strip().lower()
        if text in ('1', 'true', 'yes', 'on'):
            return True
        if text in ('0', 'false', 'no', 'off', ''):
            return False
        raise QueryError(f'{label} must be 0 or 1.')

    @staticmethod
    def _integer(value: str | int, label: str, minimum: int, maximum: int) -> int:
        try:
            parsed = int(str(value))
        except (TypeError, ValueError):
            raise QueryError(f'{label} must be an integer.')
        if parsed < minimum or parsed > maximum:
            raise QueryError(f'{label} must be {minimum}..{maximum}.')
        return parsed
