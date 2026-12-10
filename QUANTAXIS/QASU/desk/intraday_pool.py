"""盘中关注池：持仓 ∪ 自选 ∪ 漏斗候选，服务端解析且有界。

盘中不能把全市场塞进请求：这里只解析三类"用户/策略真正关心"的证券，
合并去重后按上限截断，并把每个来源的数量、是否截断、失败原因原样返回。
任何来源失败都不会伪造标的，只会记入 ``errors``。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable

LOGGER = logging.getLogger(__name__)

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_WATCHLIST = 200
MAX_FUNNEL = 50
FUNNEL_SIGNALS = ('buy', 'watch')
FUNNEL_RUN_STATUSES = ('completed', 'partial')
IDENTITY = re.compile(r'^(SH|SZ|BJ):[0-9]{6}$')
TIMEOUT_MS = 15000


class IntradayPool:
    """Resolve the bounded intraday watch pool from holdings, watchlist and funnel."""

    def __init__(self, database, realtime_database=None, limit: int = DEFAULT_LIMIT, *, environment: str):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError('explicit intraday pool environment required')
        self.database = database
        self.realtime_database = realtime_database
        self.environment = environment.strip()
        self.limit = max(1, min(int(limit), MAX_LIMIT))

    # ------------------------------------------------------------------ sources
    def _holdings(self) -> list[str]:
        from QUANTAXIS.QASU.desk.account_repository import AccountRepository

        realtime = self.realtime_database
        if realtime is None:
            realtime = self.database.client.QAREALTIME
        return list(AccountRepository(self.database, realtime, environment=self.environment).held_securities())

    def _watchlist(self) -> list[str]:
        rows = self.database.chan_watchlist.find(
            {}, {'security_id': 1}, max_time_ms=TIMEOUT_MS).limit(MAX_WATCHLIST)
        return [str(row.get('security_id')) for row in rows
                if IDENTITY.fullmatch(str(row.get('security_id') or ''))]

    def _funnel(self) -> list[str]:
        run = self.database.funnel_scan_runs.find_one(
            {'status': {'$in': list(FUNNEL_RUN_STATUSES)}},
            {'_id': 1}, sort=[('created_at', -1)], max_time_ms=TIMEOUT_MS)
        if not run:
            return []
        rows = self.database.funnel_scan_candidates.find(
            {'run_id': run['_id'], 'signal': {'$in': list(FUNNEL_SIGNALS)}},
            {'security_id': 1, 'signal': 1},
            max_time_ms=TIMEOUT_MS).sort([('signal', 1), ('scores.total', -1)]).limit(MAX_FUNNEL)
        return [str(row.get('security_id')) for row in rows
                if IDENTITY.fullmatch(str(row.get('security_id') or ''))]

    # ------------------------------------------------------------------ resolve
    def resolve(self) -> dict[str, Any]:
        errors: list[str] = []
        holdings = self._collect('holdings', self._holdings, errors)
        watchlist = self._collect('watchlist', self._watchlist, errors)
        funnel = self._collect('funnel', self._funnel, errors)

        ordered: list[dict[str, str]] = []
        seen: set[str] = set()
        for source, ids in (('holdings', holdings), ('watchlist', watchlist), ('funnel', funnel)):
            for security_id in ids:
                if security_id in seen:
                    continue
                seen.add(security_id)
                ordered.append({'security_id': security_id, 'source': source})
        selected = ordered[:self.limit]
        return {
            'securities': [item['security_id'] for item in selected],
            'items': selected,
            'counts': {'holdings': len(holdings), 'watchlist': len(watchlist),
                       'funnel': len(funnel), 'merged': len(ordered),
                       'selected': len(selected)},
            'limit': self.limit,
            'truncated': len(ordered) > self.limit,
            'errors': errors,
        }

    def _collect(self, name: str, loader, errors: list[str]) -> list[str]:
        try:
            rows = loader()
        except Exception as exc:  # noqa: BLE001 - 单来源失败不拖垮其余来源
            LOGGER.exception('intraday pool source %s failed', name)
            errors.append(f'{name}: {type(exc).__name__}: {exc}')
            return []
        return [str(item) for item in rows if IDENTITY.fullmatch(str(item or ''))]
