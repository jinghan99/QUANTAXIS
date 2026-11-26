"""Read-only JSON endpoints for the desk UI.

Handlers only parse/validate and map errors; queries live in
``QUANTAXIS.QASU.desk.market_repository``. No market data is written here.
"""
from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

from pymongo.errors import PyMongoError

from QUANTAXIS.QASU.desk.account_repository import AccountConflict
from QUANTAXIS.QASU.desk.market_repository import (NotFound, QueryError,
                                                  Unavailable)
from QUANTAXIS.QAStrategy.trend.contracts import (TrendQueryError,
                                                  TrendUnavailable)
from QUANTAXIS.QAWebServer.basehandles import QABaseHandler

EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix='qa-desk')
TREND_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix='qa-trend')


class DeskHandler(QABaseHandler):
    def initialize(self, repository):
        self.repository = repository

    def set_default_headers(self):
        super().set_default_headers()
        self.set_header('Content-Type', 'application/json; charset=UTF-8')

    async def run_query(self, function, *args, executor=EXECUTOR, **kwargs):
        if self._finished:
            return
        try:
            payload = await asyncio.get_running_loop().run_in_executor(
                executor, lambda: function(*args, **kwargs))
        except QueryError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
            return
        except TrendQueryError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
            return
        except AccountConflict as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})
            return
        except NotFound as exc:
            self.set_status(404)
            self.finish({'status': 'unavailable', 'error': str(exc)})
            return
        except (Unavailable, TrendUnavailable) as exc:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error': str(exc)})
            return
        except PyMongoError as exc:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error_type': type(exc).__name__})
            return
        if not self._finished:
            self.write(payload)

    def write_error(self, status_code, **kwargs):
        self.set_status(status_code)
        self.set_header('Content-Type', 'application/json; charset=UTF-8')
        self.finish({'status': 'failed', 'http_status': status_code})


class DeskOverviewHandler(DeskHandler):
    async def get(self):
        await self.run_query(self.repository.overview)


class DeskMarketOverviewHandler(DeskHandler):
    async def get(self):
        await self.run_query(
            self.repository.market_overview,
            self.get_argument('board', 'all'),
            self.get_argument('sort', 'change_pct'),
            self.get_argument('order', 'desc'),
            self.get_argument('limit', '50'),
            self.get_argument('offset', '0'),
        )


class DeskSecuritiesHandler(DeskHandler):
    async def get(self):
        await self.run_query(self.repository.securities,
                             self.get_argument('query', ''),
                             self.get_argument('limit', '50'))


class DeskSecurityProfileHandler(DeskHandler):
    async def get(self):
        await self.run_query(self.repository.security_profile,
                             self.get_argument('security', ''))


class DeskUniverseHandler(DeskHandler):
    async def get(self):
        await self.run_query(self.repository.universe)


class DeskFunnelJobHandler(DeskHandler):
    """Manually run or list one funnel data job (board / benchmark / financial)."""

    KINDS = ('board', 'benchmark', 'financial')

    async def get(self):
        kind = self.get_argument('kind', 'board')
        limit = self.get_argument('limit', '20')
        if kind not in self.KINDS:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'kind must be board, benchmark or financial.'})
            return
        await self.run_query(self.repository.funnel_job_runs, kind, limit)

    async def post(self):
        try:
            payload = json.loads(self.request.body.decode('utf-8'))
            kind = payload.get('kind')
        except (ValueError, UnicodeError):
            payload, kind = None, None
        if kind not in self.KINDS:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'kind must be board, benchmark or financial.'})
            return
        try:
            result = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(EXECUTOR, self.run_job, kind),
                timeout=180)
        except asyncio.TimeoutError:
            self.set_status(504)
            self.finish({'status': 'timeout', 'error': 'job exceeded 180s; it may still be running.'})
            return
        if not self._finished:
            self.write(result)

    @staticmethod
    def run_job(kind):
        from QUANTAXIS.QASU.funnel import daily_jobs
        functions = {
            'board': daily_jobs.collect_board_data_job,
            'benchmark': daily_jobs.collect_benchmark_job,
            'financial': daily_jobs.collect_financial_job,
        }
        return functions[kind]()


class DeskAccountsHandler(DeskHandler):
    def initialize(self, repository, accounts):
        self.repository = repository
        self.accounts = accounts

    async def get(self, cookie=None, action=None):
        model = self.get_argument('model', 'backtest').strip().lower()
        if cookie is None:
            await self.run_query(self.accounts.list, model)
        elif action == 'positions':
            await self.run_query(self.accounts.positions, model, cookie)
        else:
            await self.run_query(self.accounts.detail, model, cookie)

    async def post(self, cookie=None, action=None):
        try:
            payload = json.loads(self.request.body.decode('utf-8'))
        except (ValueError, UnicodeError):
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'Valid UTF-8 JSON body required.'})
            return
        model = str(payload.get('model', 'backtest')).strip().lower()
        if cookie is None:
            await self.run_query(self.accounts.create, model, payload.get('cookie', ''),
                                 payload.get('initial_cash'), payload.get('portfolio', 'QAPaperTrade'))
        elif action == 'funds':
            await self.run_query(self.accounts.funds, model, cookie,
                                 payload.get('amount'), payload.get('note', 'manual adjustment'))
        elif action == 'positions':
            await self.run_query(self.accounts.open_position, model, cookie,
                                 payload.get('security_id'), payload.get('quantity'),
                                 payload.get('price'), payload.get('note', 'manual position'))
        elif action == 'imports':
            await self.run_query(self.accounts.import_positions, model, cookie,
                                 payload.get('cash'), payload.get('positions'),
                                 payload.get('portfolio', 'QAPaperTrade'),
                                 payload.get('note', '期初持仓导入'))
        else:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'POST /funds, /positions or /imports required.'})

    async def delete(self, cookie, code=None):
        model = self.get_argument('model', 'backtest').strip().lower()
        if not code:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'DELETE /positions/{security_id} required.'})
            return
        await self.run_query(self.accounts.close_position, model, cookie, code)


class DeskPositionOpsHandler(DeskHandler):
    def initialize(self, repository, accounts):
        self.repository = repository
        self.accounts = accounts

    async def get(self):
        security = self.get_argument('security_id', '').strip()
        model = self.get_argument('model', '').strip().lower()
        await self.run_query(self.accounts.position_operations, security, model or None)


class DeskKlineHandler(DeskHandler):
    async def get(self):
        await self.run_query(
            self.repository.kline,
            self.get_argument('security', ''),
            self.get_argument('start', None),
            self.get_argument('end', None),
            self.get_argument('adjust', 'qfq'),
        )


class DeskTrendRankingHandler(DeskHandler):
    def initialize(self, service):
        self.trend_service = service

    async def get(self):
        strong_only = self.get_argument('strong_only', '0').strip().lower()
        if strong_only not in ('0', '1', 'true', 'false', 'yes', 'no', 'on', 'off'):
            self.set_status(400)
            self.finish({'status': 'failed', 'error': 'strong_only must be 0 or 1.'})
            return
        await self.run_query(
            self.trend_service.ranking,
            self.get_argument('board_kind', 'long_60').strip().lower(),
            self.get_argument('board', 'all').strip().lower(),
            self.get_argument('limit', '50'),
            self.get_argument('offset', '0'),
            self.get_argument('min_score', '0'),
            strong_only in ('1', 'true', 'yes', 'on'),
            executor=TREND_EXECUTOR,
        )


def desk_routes(repository, accounts, trend_service=None):
    routes = [
        (r'/desk/overview', DeskOverviewHandler, {'repository': repository}),
        (r'/desk/market-overview', DeskMarketOverviewHandler, {'repository': repository}),
        (r'/desk/securities', DeskSecuritiesHandler, {'repository': repository}),
        (r'/desk/security-profile', DeskSecurityProfileHandler,
         {'repository': repository}),
        (r'/desk/universe', DeskUniverseHandler, {'repository': repository}),
        (r'/desk/funnel-jobs', DeskFunnelJobHandler, {'repository': repository}),
        (r'/desk/kline', DeskKlineHandler, {'repository': repository}),
        (r'/desk/positions/operations', DeskPositionOpsHandler,
         {'repository': repository, 'accounts': accounts}),
        (r'/desk/accounts', DeskAccountsHandler,
         {'repository': repository, 'accounts': accounts}),
        (r'/desk/accounts/([A-Za-z0-9_-]{3,40})', DeskAccountsHandler,
         {'repository': repository, 'accounts': accounts}),
        (r'/desk/accounts/([A-Za-z0-9_-]{3,40})/(funds|positions|imports)', DeskAccountsHandler,
         {'repository': repository, 'accounts': accounts}),
        # Clients percent-encode the ':' separator (SH%3A600000); Tornado matches the
        # raw path and unquotes the captured group after the regex hits.
        (r'/desk/accounts/([A-Za-z0-9_-]{3,40})/positions/((?:SH|SZ|BJ)(?::|%3[Aa])[0-9]{6})',
         DeskAccountsHandler, {'repository': repository, 'accounts': accounts}),
    ]
    if trend_service is not None:
        routes.append((r'/desk/trend-ranking', DeskTrendRankingHandler,
                       {'service': trend_service}))
    return routes
