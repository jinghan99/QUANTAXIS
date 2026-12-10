"""VPA 扫描终态语义：unavailable 属于降级，不能记成 completed。"""
from __future__ import annotations

import importlib
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]


def load_scanner_module():
    name = '_qa_vpa_under_test'
    if name not in sys.modules:
        path = ROOT / 'QUANTAXIS/QAStrategy/vpa/__init__.py'
        spec = importlib.util.spec_from_file_location(
            name, path, submodule_search_locations=[str(path.parent)])
        assert spec is not None and spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        spec.loader.exec_module(package)
    return importlib.import_module(name + '.scanner')


scanner = load_scanner_module()


class RunStatusTests(unittest.TestCase):
    def status(self, cancelled: bool, **counters) -> str:
        return scanner.DailyVpaScanner._run_status(cancelled, counters)

    def test_clean_scan_is_completed(self) -> None:
        self.assertEqual(self.status(False, failed=0, unavailable=0, skipped=0), 'completed')

    def test_missing_inputs_make_the_run_partial(self) -> None:
        # 2026-11-25 的 60min 扫描：4 只可算、5564 只缺当日复权因子。
        self.assertEqual(self.status(False, succeeded=4, failed=0, unavailable=5564), 'partial')

    def test_failures_make_the_run_partial(self) -> None:
        self.assertEqual(self.status(False, failed=3, unavailable=0), 'partial')

    def test_cancel_wins_over_degradation(self) -> None:
        self.assertEqual(self.status(True, failed=1, unavailable=9), 'cancelled')


class FailedRunReceiptTests(unittest.TestCase):
    """扫描在写运行回执前中断时，接口返回的 run_id 仍必须可查。"""

    class _Repository:
        def __init__(self, existing=None):
            self.rows = dict(existing or {})
            self.calls = []

        def get_run(self, run_id):
            return self.rows.get(run_id)

        def start_run(self, run_id, as_of_date, total, timeframe="day", **fields):
            self.calls.append(("start", run_id, as_of_date, total, timeframe))
            self.rows[run_id] = {"run_id": run_id, "status": "running",
                                 "timeframe": timeframe, "as_of_date": as_of_date}

        def finish_run(self, run_id, status, **fields):
            self.calls.append(("finish", run_id, status, fields))
            self.rows[run_id].update(status=status, **fields)

    class _Inputs:
        db = None

    def build(self, repository):
        return scanner.DailyVpaScanner(
            self._Inputs(), repository, types.SimpleNamespace(minimum_bars=200),
            code_version="test", owner_host="test-host")

    def test_missing_run_is_recorded_as_failed(self):
        repository = self._Repository()
        error = RuntimeError("aggregate exceeded time limit")
        self.build(repository)._record_failed_run("run-1", "2026-11-26", "60min", error)
        self.assertIn("run-1", repository.rows)
        self.assertEqual(repository.rows["run-1"]["status"], "failed")
        self.assertEqual(repository.rows["run-1"]["timeframe"], "60min")
        self.assertEqual(repository.rows["run-1"]["reasons"],
                         ["RuntimeError: aggregate exceeded time limit"])

    def test_existing_run_is_left_untouched(self):
        repository = self._Repository({"run-2": {"run_id": "run-2", "status": "running"}})
        self.build(repository)._record_failed_run(
            "run-2", "2026-11-26", "60min", RuntimeError("boom"))
        self.assertEqual(repository.rows["run-2"]["status"], "running")
        self.assertEqual(repository.calls, [])


class IntradayUniverseTests(unittest.TestCase):
    """60 分钟候选集必须来自 canonical 日线，不得对百万条分钟线做全量聚合。"""

    class _Cursor(list):
        def sort(self, *args, **kwargs):
            return self

    class _Collection:
        def __init__(self, rows, distinct_value=None):
            self.rows = rows
            self.distinct_value = distinct_value or []
            self.aggregate_calls = 0

        def find(self, *args, **kwargs):
            return IntradayUniverseTests._Cursor(self.rows)

        def aggregate(self, *args, **kwargs):
            self.aggregate_calls += 1
            raise AssertionError("60min universe must not aggregate stock_min")

    class _Db:
        def __init__(self):
            self.stock_day_qfq_canonical = IntradayUniverseTests._Collection(
                [{"security_id": "SH:600000"}, {"security_id": "SZ:000001"}])
            self.stock_list = IntradayUniverseTests._Collection(
                [{"security_id": "SH:600000", "name": "浦发银行"},
                 {"security_id": "SZ:000001", "name": "平安银行"}])
            self.stock_min = IntradayUniverseTests._Collection([])

    def test_intraday_universe_uses_canonical(self):
        db = self._Db()

        class _Inputs:
            pass

        inputs = _Inputs()
        inputs.db = db
        instance = scanner.DailyVpaScanner(
            inputs, object(), types.SimpleNamespace(minimum_bars=200),
            code_version="test", owner_host="test-host")
        rows = instance.universe("60min")
        self.assertEqual([row["security_id"] for row in rows], ["SH:600000", "SZ:000001"])
        self.assertEqual(db.stock_min.aggregate_calls, 0)


if __name__ == '__main__':
    unittest.main()
