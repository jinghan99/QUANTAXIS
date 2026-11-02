"""Opt-in research funnel HTTP surface, independent of QA's account bootstrap."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pymongo.errors import PyMongoError
from tornado.web import RequestHandler


class FunnelHandler(RequestHandler):
    def initialize(self, manager: Any) -> None:
        self.manager = manager

    def set_default_headers(self) -> None:
        self.set_header('Content-Type', 'application/json; charset=UTF-8')
        self.set_header('Cache-Control', 'no-store')

    async def invoke(self, function, *args):
        try:
            return await asyncio.get_running_loop().run_in_executor(self.manager.http_executor, function, *args)
        except ValueError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
        except PyMongoError as exc:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error_type': type(exc).__name__, 'error': str(exc)})
        except RuntimeError as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})

    async def get(self, action: str | None = None, run_id: str | None = None,
                  subaction: str | None = None) -> None:
        if action == 'defaults':
            result = await self.invoke(self.manager.inputs.defaults)
        elif action == 'preflight':
            result = await self.invoke(self.manager.preflight, self.get_argument('as_of_date', ''))
        elif action == 'runs' and run_id:
            if subaction == 'cancel':
                self.set_status(405)
                self.finish({'status': 'failed', 'error': 'Cancellation requires POST.'})
                return
            if subaction == 'candidates':
                try:
                    offset, limit = int(self.get_argument('offset', '0')), int(self.get_argument('limit', '100'))
                    if not 0 <= offset <= 100000 or not 1 <= limit <= 200:
                        raise ValueError('invalid pagination')
                except ValueError:
                    self.set_status(400)
                    self.finish({'status': 'failed', 'error': 'offset=0..100000 and limit=1..200 required.'})
                    return
                rows = await self.invoke(self.manager.repository.candidates, run_id, offset, limit)
                result = {'run_id': run_id, 'offset': offset, 'limit': limit, 'items': rows}
            else:
                result = await self.invoke(self.manager.repository.run, run_id)
                if not self._finished and result is None:
                    self.set_status(404)
                    self.finish({'status': 'unavailable', 'error': 'Run not found.'})
                    return
        else:
            rows = await self.invoke(self.manager.repository.runs)
            result = {'items': rows}
        if not self._finished:
            self.write(result)

    async def post(self, action: str | None = None, run_id: str | None = None,
                   subaction: str | None = None) -> None:
        if action != 'runs' or run_id and subaction != 'cancel':
            self.set_status(405)
            self.finish({'status': 'failed', 'error': 'POST /runs or POST /runs/{id}/cancel required.'})
            return
        if run_id:
            result = await self.invoke(self.manager.cancel, run_id)
            if not self._finished and result is None:
                self.set_status(404)
                self.finish({'status': 'unavailable', 'error': 'Run not found.'})
                return
        else:
            try:
                payload = json.loads(self.request.body.decode('utf-8'))
            except (ValueError, UnicodeError):
                self.set_status(400)
                self.finish({'status': 'failed', 'error': 'Valid UTF-8 JSON required.'})
                return
            result = await self.invoke(self.manager.submit, payload)
            if not self._finished:
                self.set_status(202)
        if not self._finished:
            self.write(result)

    def write_error(self, status_code: int, **kwargs) -> None:
        self.finish({'status': 'failed', 'http_status': status_code, 'error': self._reason})


class FunnelPageHandler(RequestHandler):
    def initialize(self, page: Path) -> None:
        self.page = page

    def get(self) -> None:
        self.set_header('Content-Type', 'text/html; charset=UTF-8')
        self.set_header('Cache-Control', 'no-store')
        self.write(self.page.read_text(encoding='utf-8'))


def funnel_routes(manager: Any, page: Path) -> list[tuple]:
    return [
        (r'/strategies/funnel/?', FunnelPageHandler, {'page': page}),
        (r'/strategies/funnel/api(?:/(defaults|preflight|runs))?(?:/([0-9a-f]{32})(?:/(candidates|cancel))?)?',
         FunnelHandler, {'manager': manager}),
    ]
