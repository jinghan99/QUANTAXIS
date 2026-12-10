"""龙头战法每日调度：未挂接时 unavailable、当日已完成时跳过、正常执行入库。"""
from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[2] / 'QUANTAXIS/QASU/daily_schedule.py'
STUBBED = ('QUANTAXIS', 'QUANTAXIS.QASU', 'QUANTAXIS.QASU.collection_repository',
           'QUANTAXIS.QAUtil', 'QUANTAXIS.QAUtil.runtime_env',
           'QUANTAXIS.QAStrategy', 'QUANTAXIS.QAStrategy.dragon',
           'QUANTAXIS.QAStrategy.dragon.contracts')


def load_module():
    for name in ('QUANTAXIS', 'QUANTAXIS.QASU', 'QUANTAXIS.QAStrategy',
                 'QUANTAXIS.QAStrategy.dragon'):
        package = types.ModuleType(name)
        package.__path__ = []
        sys.modules[name] = package
    repo = types.ModuleType('QUANTAXIS.QASU.collection_repository')
    repo.TaskConflict = type('TaskConflict', (Exception,), {})
    sys.modules['QUANTAXIS.QASU.collection_repository'] = repo
    env_spec = importlib.util.spec_from_file_location(
        'QUANTAXIS.QAUtil.runtime_env',
        Path(__file__).resolve().parents[2] / 'QUANTAXIS/QAUtil/runtime_env.py')
    env_module = importlib.util.module_from_spec(env_spec)
    env_spec.loader.exec_module(env_module)
    sys.modules['QUANTAXIS.QAUtil'] = types.ModuleType('QUANTAXIS.QAUtil')
    sys.modules['QUANTAXIS.QAUtil.runtime_env'] = env_module
    contracts = types.ModuleType('QUANTAXIS.QAStrategy.dragon.contracts')

    class DragonUnavailable(RuntimeError):
        pass

    class ScanRequest:
        def __init__(self, scope='all', securities=(), as_of=None, **kwargs):
            self.scope, self.securities, self.as_of = scope, securities, as_of

    contracts.DragonUnavailable = DragonUnavailable
    contracts.ScanRequest = ScanRequest
    sys.modules['QUANTAXIS.QAStrategy.dragon.contracts'] = contracts
    spec = importlib.util.spec_from_file_location('daily_schedule_dragon_test', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, DragonUnavailable


class FakeRuns:
    def __init__(self, existing=None):
        self.existing = existing or []
        self.updated = {}

    def find_one(self, query, projection=None, **kwargs):
        return self.existing[0] if self.existing else None


class FakeCursor(list):
    def sort(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self


class FakeCollection:
    def find(self, query=None, projection=None, **kwargs):
        return FakeCursor()


class FakeDB(dict):
    def __init__(self, existing=None):
        super().__init__()
        self.runs = FakeRuns(existing)
        dict.__setitem__(self, 'dragon_scan_runs', self.runs)

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return FakeCollection()


class FakeRepository:
    def __init__(self, database):
        self.db = database
        self.created = []

    def create_run(self, task):
        self.created.append(task)
        return task, True

    def update_run(self, run_id, fields):
        self.db.runs.updated.setdefault(run_id, {}).update(fields)


class FakeScanner:
    def __init__(self, database, raise_unavailable=False):
        self.db = database
        self.repository = FakeRepository(database)
        self.source = types.SimpleNamespace(db=database)
        self.raise_unavailable = raise_unavailable
        self.calls = []

    def scan(self, request, run_id=None, progress=None):
        if self.raise_unavailable:
            raise RuntimeError('no data')
        self.calls.append((request.as_of, run_id))
        return {'status': 'completed'}


class DragonScheduleTests(unittest.TestCase):
    def setUp(self):
        self.module, self.DragonUnavailable = load_module()
        self.module.set_environment = None  # not used directly; env from os
        import os
        os.environ['QUANTAXIS_ENV'] = 'dev'
        self.addCleanup(self.module.__dict__.get('attach_dragon_scanner', lambda s: None), None)

    def test_without_scanner_is_unavailable(self):
        self.module.attach_dragon_scanner(None)
        self.assertEqual(self.module.submit_dragon_scan()['status'], 'unavailable')

    def test_already_completed_as_of_is_skipped(self):
        db = FakeDB(existing=[{'_id': 1, 'run_id': 'done'}])
        self.module.attach_dragon_scanner(FakeScanner(db))
        result = self.module.submit_dragon_scan()
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['run_id'], 'done')

    def test_runs_and_marks_running_then_finishes(self):
        db = FakeDB()
        scanner = FakeScanner(db)
        self.module.attach_dragon_scanner(scanner)
        result = self.module.submit_dragon_scan()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(scanner.calls), 1)
        self.assertEqual(db.runs.updated[result['run_id']]['status'], 'running')

    def test_database_without_bool_does_not_crash(self):
        """pymongo Database 不支持 bool()，取库时不能写 `a or b`。"""
        class StrictDB(FakeDB):
            def __bool__(self):
                raise NotImplementedError('Database objects do not implement truth value testing')

        db = StrictDB()
        scanner = FakeScanner(db)
        scanner.source = types.SimpleNamespace(db=db)
        self.module.attach_dragon_scanner(scanner)
        self.assertEqual(self.module.submit_dragon_scan()['status'], 'completed')

    def test_unavailable_dragon_data_is_recorded_not_hidden(self):
        db = FakeDB()
        scanner = FakeScanner(db)
        scanner.scan = mock.Mock(side_effect=self.DragonUnavailable('无可用交易日'))
        self.module.attach_dragon_scanner(scanner)
        result = self.module.submit_dragon_scan()
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(db.runs.updated[result['run_id']]['status'], 'unavailable')


if __name__ == '__main__':
    unittest.main()


class DragonScheduleRegistrationTests(unittest.TestCase):
    def test_registers_weekday_window_with_expected_cron(self):
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
        except ImportError:  # pragma: no cover
            self.skipTest('apscheduler unavailable')
        module, _ = load_module()
        scheduler = BackgroundScheduler()
        scheduler.start()
        scanner = FakeScanner(FakeDB())
        try:
            module.register_dragon_scan(scheduler, scanner)
            job = scheduler.get_job(module.DRAGON_SCAN_JOB_ID)
            self.assertIsNotNone(job)
            fields = {f.name: str(f) for f in job.trigger.fields}
            self.assertEqual(fields['day_of_week'], 'mon-fri')
            self.assertEqual(fields['hour'], '18-23')
            self.assertEqual(fields['minute'], '15,45')
            self.assertEqual(str(job.trigger.timezone), 'Asia/Shanghai')
        finally:
            if scheduler.running:
                scheduler.shutdown(wait=False)
