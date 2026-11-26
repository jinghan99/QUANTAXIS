"""Explicit Sina board definitions and membership source.

Board names and codes come from the same Sina board-money-flow endpoint used by
``board_flow.py`` so the funnel can join real board flow without a fuzzy name
map. Membership is a current snapshot only; this adapter never invents a
historical as-of date.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import requests

from .board_flow import BoardFlowRow, BoardFlowSourceError, SinaBoardFlowSource

SHANGHAI = ZoneInfo('Asia/Shanghai')


class BoardDataSourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class BoardDefinitionRow:
    board_id: str
    board_name: str
    board_type: str
    board_code: str
    source: str
    source_quality: str
    observed_at: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class BoardMembershipRow:
    as_of_date: str
    board_id: str
    board_name: str
    board_type: str
    security_id: str
    code: str
    exchange: str
    source: str
    source_quality: str
    observed_at: str

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def exchange_for_symbol(symbol: str) -> tuple[str, str] | None:
    text = str(symbol or '').strip().lower()
    if len(text) < 3:
        return None
    prefix, code = text[:2], text[2:]
    if len(code) != 6 or not code.isdigit():
        return None
    exchange = {'sh': 'SH', 'sz': 'SZ', 'bj': 'BJ'}.get(prefix)
    if exchange is None:
        return None
    return exchange, code


class SinaBoardDataSource:
    """Fetch board definitions and current members from Sina."""

    name = 'sina'
    member_endpoint = ('https://vip.stock.finance.sina.com.cn/quotes_service/api/'
                       'json_v2.php/Market_Center.getHQNodeData')

    def __init__(self, *, timeout: float = 15.0, proxy: str | None = None,
                 session: requests.Session | None = None):
        self.timeout = timeout
        self.proxy = proxy
        self.session = session or requests.Session()

    def fetch_flow_rows(self, board_types: Iterable[str] = ('industry', 'concept'),
                        limit: int = 300) -> list[BoardFlowRow]:
        return SinaBoardFlowSource(timeout=self.timeout, proxy=self.proxy,
                                   session=self.session).fetch(board_types, limit)

    def definitions(self, flow_rows: Iterable[BoardFlowRow]) -> list[BoardDefinitionRow]:
        result = []
        seen = set()
        for row in flow_rows:
            board_id = f'sina:{row.board_code}'
            if not row.board_code or board_id in seen:
                continue
            seen.add(board_id)
            result.append(BoardDefinitionRow(
                board_id=board_id,
                board_name=row.board_name,
                board_type=row.board_type,
                board_code=row.board_code,
                source=self.name,
                source_quality=row.source_quality,
                observed_at=row.observed_at,
                metadata={
                    'cate_type': row.board_code.split('_', 1)[0] if '_' in row.board_code else '',
                    'flow_rank': row.rank,
                    'flow_amount': row.amount,
                    'flow_source': row.provider,
                },
            ))
        return result

    def fetch_members(self, definitions: Iterable[BoardDefinitionRow],
                      *, limit_per_board: int = 10000) -> list[BoardMembershipRow]:
        result: list[BoardMembershipRow] = []
        seen: set[tuple[str, str]] = set()
        for definition in definitions:
            page = 1
            fetched = 0
            while fetched < limit_per_board:
                params = {'page': page, 'num': 100, 'sort': 'symbol', 'asc': 1,
                          'node': definition.board_code}
                try:
                    response = self.session.get(
                        self.member_endpoint, params=params, timeout=self.timeout,
                        headers={'User-Agent': 'Mozilla/5.0',
                                 'Referer': 'https://finance.sina.com.cn/'},
                        proxies=({'http': self.proxy, 'https': self.proxy}
                                 if self.proxy else None),
                    )
                except requests.RequestException as exc:
                    raise BoardDataSourceError(
                        f"sina board members request failed for {definition.board_name}: "
                        f'{type(exc).__name__}: {exc}') from exc
                if response.status_code != 200:
                    raise BoardDataSourceError(
                        f'sina board members HTTP {response.status_code} for '
                        f'{definition.board_name}')
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise BoardDataSourceError(
                        f'sina board members returned non-JSON for {definition.board_name}') from exc
                if not isinstance(payload, list):
                    raise BoardDataSourceError(
                        f'sina board members response is not a list for {definition.board_name}')
                if not payload:
                    break
                for item in payload:
                    if fetched >= limit_per_board:
                        break
                    if not isinstance(item, dict):
                        continue
                    identity = exchange_for_symbol(item.get('symbol') or '')
                    if identity is None:
                        continue
                    exchange, code = identity
                    key = (definition.board_id, f'{exchange}:{code}')
                    if key in seen:
                        continue
                    seen.add(key)
                    as_of = (datetime.fromisoformat(definition.observed_at)
                             .astimezone(SHANGHAI).date().isoformat())
                    result.append(BoardMembershipRow(
                        as_of_date=as_of,
                        board_id=definition.board_id,
                        board_name=definition.board_name,
                        board_type=definition.board_type,
                        security_id=key[1],
                        code=code,
                        exchange=exchange,
                        source=self.name,
                        source_quality=definition.source_quality,
                        observed_at=definition.observed_at,
                    ))
                    fetched += 1
                if len(payload) < 100:
                    break
                page += 1
        if not result:
            raise BoardDataSourceError('no board membership rows returned')
        return result


def collect_board_data(*, source: str = 'sina', board_types: Iterable[str] = ('industry', 'concept'),
                       limit: int = 300, limit_per_board: int = 10000,
                       timeout: float = 15.0, proxy: str | None = None
                       ) -> tuple[list[BoardFlowRow], list[BoardDefinitionRow],
                                  list[BoardMembershipRow]]:
    if source != 'sina':
        raise BoardDataSourceError(f'unsupported board data source: {source}')
    adapter = SinaBoardDataSource(timeout=timeout, proxy=proxy)
    flow_rows = adapter.fetch_flow_rows(board_types, limit)
    definitions = adapter.definitions(flow_rows)
    if not definitions:
        raise BoardDataSourceError('no board definitions derived from source rows')
    memberships = adapter.fetch_members(definitions, limit_per_board=limit_per_board)
    return flow_rows, definitions, memberships
