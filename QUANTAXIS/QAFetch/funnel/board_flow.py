"""Explicit board fund-flow source adapters.

No database writes, strategy scoring or automatic source fallback happen here.
The caller must choose a source. Sina is an explicit alternative used when the
EastMoney endpoint is unreachable; it is never silently substituted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urlencode

import requests


class BoardFlowSourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class BoardFlowRow:
    board_name: str
    board_code: str
    board_type: str
    pct_change: float | None
    main_net_inflow: float | None
    main_net_inflow_ratio_pct: float | None
    amount: float | None
    rank: int | None
    provider: str
    source: str
    observed_at: str
    trade_date: str | None = None
    trade_date_source: str = 'not_reported'
    source_quality: str = 'ok'

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _float(value: Any) -> float | None:
    if value in (None, '', '-'):
        return None
    try:
        return float(str(value).replace(',', '').replace('%', ''))
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


class SinaBoardFlowSource:
    """Sina board money-flow endpoint (explicit, real net inflow in CNY)."""

    name = 'sina'
    endpoint = ('https://vip.stock.finance.sina.com.cn/quotes_service/api/'
                'json_v2.php/MoneyFlow.ssl_bkzj_bk')
    FLOW_KIND = {'industry': '2', 'concept': '1'}

    def __init__(self, *, timeout: float = 10.0, proxy: str | None = None,
                 session: requests.Session | None = None):
        self.timeout = timeout
        self.proxy = proxy
        self.session = session or requests.Session()

    def fetch(self, board_types: Iterable[str] = ('industry', 'concept'),
              limit: int = 200) -> list[BoardFlowRow]:
        observed = datetime.now(timezone.utc).isoformat()
        rows: list[BoardFlowRow] = []
        for board_type in board_types:
            kind = self.FLOW_KIND.get(board_type)
            if kind is None:
                raise BoardFlowSourceError(f'unsupported board type: {board_type}')
            page = 1
            added_for_type = 0
            while added_for_type < limit:
                params = {'page': page, 'num': 100, 'sort': 'netamount',
                          'asc': 0, 'fenlei': kind}
                try:
                    response = self.session.get(
                        self.endpoint, params=params, timeout=self.timeout,
                        headers={'User-Agent': 'Mozilla/5.0',
                                 'Referer': 'https://finance.sina.com.cn/'},
                        proxies={'http': self.proxy, 'https': self.proxy} if self.proxy else None,
                    )
                except requests.RequestException as exc:
                    raise BoardFlowSourceError(
                        f'sina board flow request failed: {type(exc).__name__}: {exc}') from exc
                if response.status_code != 200:
                    raise BoardFlowSourceError(f'sina board flow HTTP {response.status_code}')
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise BoardFlowSourceError('sina board flow returned non-JSON') from exc
                if not isinstance(payload, list):
                    raise BoardFlowSourceError('sina board flow response is not a list')
                if not payload:
                    break
                for item in payload:
                    if added_for_type >= limit:
                        break
                    if not isinstance(item, dict) or not item.get('name'):
                        continue
                    net = _float(item.get('netamount'))
                    in_amount = _float(item.get('inamount')) or 0.0
                    out_amount = _float(item.get('outamount')) or 0.0
                    ratio = _float(item.get('ratioamount'))
                    change = _float(item.get('avg_changeratio'))
                    added_for_type += 1
                    rows.append(BoardFlowRow(
                        board_name=str(item['name']),
                        board_code=str(item.get('category') or ''),
                        board_type=board_type,
                        pct_change=(change * 100.0 if change is not None else None),
                        main_net_inflow=net,
                        main_net_inflow_ratio_pct=(ratio * 100.0 if ratio is not None else None),
                        amount=(in_amount + out_amount) if (in_amount or out_amount) else None,
                        rank=added_for_type,
                        provider='sina.MoneyFlow.ssl_bkzj_bk',
                        source=self.name,
                        observed_at=observed,
                    ))
                if len(payload) < 100:
                    break
                page += 1
        if not rows:
            raise BoardFlowSourceError('no board flow rows returned')
        return rows


class EastMoneyBoardFlowSource:
    """Source-compatible EastMoney adapter via akshare; explicit source only."""

    name = 'eastmoney'

    def fetch(self, board_types: Iterable[str] = ('industry', 'concept'),
              limit: int = 200) -> list[BoardFlowRow]:
        try:
            import akshare as ak
        except ImportError as exc:
            raise BoardFlowSourceError(
                'akshare is required for the EastMoney board flow source') from exc
        observed = datetime.now(timezone.utc).isoformat()
        rows: list[BoardFlowRow] = []
        for board_type in board_types:
            sector_type = '行业资金流' if board_type == 'industry' else '概念资金流'
            try:
                frame = ak.stock_sector_fund_flow_rank(indicator='今日', sector_type=sector_type)
            except Exception as exc:
                raise BoardFlowSourceError(
                    f'eastmoney board flow failed: {type(exc).__name__}: {exc}') from exc
            if frame is None or frame.empty:
                continue
            for index, item in enumerate(frame.head(limit).to_dict('records'), start=1):
                name = str(item.get('名称') or item.get('板块名称') or '').strip()
                if not name:
                    continue
                net = _float(item.get('主力净流入') or item.get('净流入'))
                pct = _float(item.get('涨跌幅'))
                rows.append(BoardFlowRow(
                    board_name=name,
                    board_code=str(item.get('板块代码') or item.get('代码') or ''),
                    board_type=board_type,
                    pct_change=pct,
                    main_net_inflow=net,
                    main_net_inflow_ratio_pct=_float(item.get('主力净流入-净占比')),
                    amount=_float(item.get('成交额')),
                    rank=index,
                    provider='akshare.stock_sector_fund_flow_rank',
                    source=self.name,
                    observed_at=observed,
                ))
        if not rows:
            raise BoardFlowSourceError('no EastMoney board flow rows returned')
        return rows


def collect_board_flow(source: str = 'sina', *,
                       board_types: Iterable[str] = ('industry', 'concept'),
                       limit: int = 200, timeout: float = 10.0,
                       proxy: str | None = None) -> list[BoardFlowRow]:
    """Explicit source selection; no automatic fallback between sources."""
    if source == 'sina':
        return SinaBoardFlowSource(timeout=timeout, proxy=proxy).fetch(board_types, limit)
    if source == 'eastmoney':
        return EastMoneyBoardFlowSource().fetch(board_types, limit)
    raise BoardFlowSourceError(f'unsupported board flow source: {source}')
