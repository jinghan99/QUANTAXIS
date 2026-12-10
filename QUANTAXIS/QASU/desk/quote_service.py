"""实时报价服务：短 TTL 缓存 + 有界批量 + 明确会话状态。

只做读取与缓存，不写数据库；报价不可用直接抛 ``QuoteUnavailable``，由 Handler
映射为 503，页面据此显示"实时报价不可用"，不会用上一笔价格冒充最新价。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

from QUANTAXIS.QAFetch.quote_source import QuoteUnavailable, TdxQuoteSource

LOGGER = logging.getLogger(__name__)
SHANGHAI = ZoneInfo('Asia/Shanghai')

DEFAULT_TTL = 3.0
MAX_CACHE = 500
MAX_SECURITIES = 50
#: 大盘指数：与行情中心的口径一致（上证/深证/创业板/科创50/北证50）。
INDEX_SECURITIES = {
    'sh': ('SH', '000001'),
    'sz': ('SZ', '399001'),
    'cyb': ('SZ', '399006'),
    'kcb': ('SH', '000688'),
    'bj50': ('BJ', '899050'),
}
INDEX_LABELS = {'sh': '上证指数', 'sz': '深证成指', 'cyb': '创业板指',
                'kcb': '科创50', 'bj50': '北证50'}


class QuoteService:
    def __init__(self, source=None, ttl: float = DEFAULT_TTL,
                 max_securities: int = MAX_SECURITIES, clock=time.monotonic):
        self.source = source or TdxQuoteSource()
        self.ttl = float(ttl)
        self.max_securities = int(max_securities)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict]] = {}

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def session_state(moment: datetime | None = None) -> str:
        current = moment or datetime.now(SHANGHAI)
        if current.weekday() >= 5:
            return 'closed'
        clock = current.strftime('%H:%M')
        if '09:30' <= clock <= '11:30' or '13:00' <= clock <= '15:00':
            return 'open'
        return 'closed'

    def _cached(self, security_id: str) -> dict | None:
        with self._lock:
            entry = self._cache.get(security_id)
        if entry is None:
            return None
        stamp, item = entry
        return dict(item) if self._clock() - stamp <= self.ttl else None

    def _store(self, items: Iterable[dict]) -> None:
        now = self._clock()
        with self._lock:
            for item in items:
                self._cache[item['security_id']] = (now, dict(item))
            if len(self._cache) > MAX_CACHE:
                # 淘汰最久未写入的条目，保留最近 MAX_CACHE - 100 个
                excess = len(self._cache) - (MAX_CACHE - 100)
                for key in sorted(self._cache, key=lambda k: self._cache[k][0])[:excess]:
                    self._cache.pop(key, None)

    # --------------------------------------------------------------------- main
    def get(self, securities: Iterable[str] = (), indices: Iterable[str] = ()) -> dict:
        wanted: list[tuple[str, str]] = []
        seen: set[str] = set()
        for raw in securities:
            security_id = str(raw).strip().upper()
            if not security_id:
                continue
            market, _, code = security_id.partition(':')
            if market not in ('SH', 'SZ', 'BJ') or not (code.isdigit() and len(code) == 6):
                raise ValueError(f'securities must look like SH:600000, SZ:000001 or BJ:920002: {raw}')
            if security_id not in seen:
                seen.add(security_id)
                wanted.append((market, code))
        for key in indices:
            entry = INDEX_SECURITIES.get(str(key).strip().lower())
            if entry is None:
                raise ValueError('indices must be one of: ' + ', '.join(INDEX_SECURITIES))
            security_id = f'{entry[0]}:{entry[1]}'
            if security_id not in seen:
                seen.add(security_id)
                wanted.append(entry)
        if not wanted:
            raise ValueError('provide securities and/or indices')
        if len(wanted) > self.max_securities:
            raise ValueError(f'at most {self.max_securities} quotes per request')

        hits, missing = [], []
        for market, code in wanted:
            security_id = f'{market}:{code}'
            cached = self._cached(security_id)
            if cached is not None:
                hits.append(cached)
            else:
                missing.append((market, code))

        if missing:
            fetched = self.source.fetch(missing)
            self._store(fetched)
            hits.extend(fetched)

        order = {f'{market}:{code}': position for position, (market, code) in enumerate(wanted)}
        items = sorted((dict(item) for item in hits if item['security_id'] in order),
                       key=lambda item: order[item['security_id']])
        returned = {item['security_id'] for item in items}
        not_returned = [sid for sid in order if sid not in returned]
        index_ids = {f'{market}:{code}' for market, code in INDEX_SECURITIES.values()}
        labels = {f'{market}:{code}': INDEX_LABELS[key]
                  for key, (market, code) in INDEX_SECURITIES.items()}
        for item in items:
            item['kind'] = 'index' if item['security_id'] in index_ids else 'stock'
            if item['security_id'] in labels:
                item['name'] = labels[item['security_id']]
            # 0 价表示尚无成交（停牌、未开盘），不能当作真实价格或 -100% 涨跌
            item['no_trade'] = not item['price'] > 0
            if item['no_trade']:
                item['price'] = None
                item['change_pct'] = None
        no_trade = [item['security_id'] for item in items if item['no_trade']]
        now = datetime.now(SHANGHAI)
        session = self.session_state(now)
        reasons = []
        if not_returned:
            reasons.append(f'{len(not_returned)} 只证券未返回报价')
        if no_trade:
            reasons.append(f'{len(no_trade)} 只证券尚无成交')
        if not_returned or no_trade:
            status = 'partial'
        elif session != 'open':
            status = 'degraded'
            reasons.append('非交易时段，价格为最近成交快照')
        else:
            status = 'available'
        return {
            'status': status,
            'reason': '；'.join(reasons) or None,
            'as_of': now.isoformat(),
            'session': session,
            'source': 'TDX',
            'delayed': session != 'open',
            'not_returned': not_returned,
            'no_trade': no_trade,
            'cache': 'miss' if missing else 'hit',
            'ttl_seconds': self.ttl,
            'items': items,
        }
