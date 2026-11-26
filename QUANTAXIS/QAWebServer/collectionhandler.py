"""Opt-in Tornado endpoints, registered only by the new launcher."""
import asyncio
import json

from pymongo.errors import PyMongoError
from QUANTAXIS.QAWebServer.basehandles import QABaseHandler
from QUANTAXIS.QASU.collection_repository import TaskConflict


class CollectionHandler(QABaseHandler):
    def initialize(self, manager):
        self.manager = manager

    async def invoke(self, function, *args):
        try:
            return await asyncio.get_running_loop().run_in_executor(self.manager.http_executor, function, *args)
        except ValueError as exc:
            self.set_status(400)
            self.finish({'status': 'failed', 'error': str(exc)})
        except TaskConflict as exc:
            self.set_status(409)
            self.finish({'status': 'conflict', 'error': str(exc)})
        except PyMongoError as exc:
            self.set_status(503)
            self.finish({'status': 'unavailable', 'error_type': type(exc).__name__})

    def write_error(self, status_code, **kwargs):
        self.set_header('Content-Type', 'application/json; charset=UTF-8')
        self.finish({'status': 'failed', 'http_status': status_code})

    async def get(self, task_id=None, action=None):
        if action == 'cancel':
            self.set_status(405)
            self.finish({'status': 'failed', 'error': 'Cancellation requires POST.'})
            return
        repository = self.manager.repository
        if self.request.path.rstrip('/').endswith('/calendar'):
            from datetime import date
            from QUANTAXIS.QAFetch.trading_calendar import MongoTradingCalendar
            market = self.get_argument('market', 'SH')
            start = date.fromisoformat(self.get_argument('start'))
            end = date.fromisoformat(self.get_argument('end'))
            calendar = MongoTradingCalendar(repository.db)
            window = calendar.window(market, start, end)
            self.write({'status': 'available', 'market': market,
                        'start_date': start.isoformat(), 'end_date': end.isoformat(),
                        'sessions': [day.isoformat() for day in window['sessions']],
                        'session_count': len(window['sessions']),
                        'coverage': calendar.coverage(market),
                        'sources': window['sources'],
                        'data_version': window['data_version'],
                        'available_at': window['available_at'].isoformat()})
            return
        if self.request.path.rstrip('/').endswith('/overview'):
            result = await self.invoke(repository.data_overview)
            if not self._finished:
                self.write(result)
            return
        if task_id:
            task = await self.invoke(repository.task, task_id)
            if self._finished:
                return
            if not task:
                self.set_status(404)
                self.write({'status': 'unavailable', 'error': 'Task not found.'})
                return
            if action == 'items':
                try:
                    offset, limit = int(self.get_argument('offset', '0')), int(self.get_argument('limit', '100'))
                    if not 0 <= offset <= 100000 or not 1 <= limit <= 200:
                        raise ValueError()
                except ValueError:
                    self.set_status(400)
                    self.write({'status': 'failed', 'error': 'offset=0..100000, limit=1..200 required.'})
                    return
                items = await self.invoke(repository.items, task_id, offset, limit)
                if not self._finished:
                    self.write({'task_id': task_id, 'offset': offset, 'limit': limit, 'items': items})
            else:
                self.write(task)
        else:
            tasks = await self.invoke(repository.tasks, 20)
            if not self._finished:
                self.write({'tasks': tasks})

    async def post(self, task_id=None, action=None):
        if task_id:
            if action not in ('cancel', 'repair'):
                self.set_status(405)
                self.write({'status': 'failed', 'error': 'Use POST /tasks/{id}/cancel or /repair.'})
                return
            function = self.manager.cancel if action == 'cancel' else self.manager.repair
            task = await self.invoke(function, task_id)
            if self._finished:
                return
            if not task:
                self.set_status(404)
                self.write({'status': 'unavailable', 'error': 'Task not found.'})
            else:
                if action == 'repair':
                    self.set_status(202)
                self.write(task)
            return
        try:
            payload = json.loads(self.request.body.decode('utf-8'))
        except (ValueError, UnicodeError):
            self.set_status(400)
            self.write({'status': 'failed', 'error': 'Valid UTF-8 JSON body required.'})
            return
        task = await self.invoke(self.manager.submit, payload)
        if not self._finished:
            self.set_status(202)
            self.write(task)


def collection_routes(manager):
    return [
        (r'/data/calendar', CollectionHandler, {'manager': manager}),
        (r'/data/collection/overview', CollectionHandler, {'manager': manager}),
        (r'/data/collection/tasks', CollectionHandler, {'manager': manager}),
        (r'/data/collection/tasks/([0-9a-f]{32})(?:/(items|cancel|repair))?', CollectionHandler, {'manager': manager}),
    ]
