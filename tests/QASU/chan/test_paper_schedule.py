"""D3：模拟盘调度层测试（不启动 APScheduler、不连库）。"""
from __future__ import annotations

import os
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan import RawBar
from QUANTAXIS.QASU.chan.paper_schedule import (
    ENV_FLAG,
    register_paper_jobs,
    run_close,
    run_confirm,
    with_retry,
)


class Recorder:
    def __init__(self):
        self.jobs = []

    def add_job(self, func, trigger, **kwargs):
        self.jobs.append({"func": func, "trigger": trigger, **kwargs})
        return kwargs.get("id")


class Sig:
    def __init__(self, dt, sig_type="B3"):
        self.type = sig_type
        self.dt = dt
        self.dt_confirm = dt
        self.uid = f"{sig_type}-{dt}"
        self.price_invalidate = 0.0
        self.price_trigger = 10.0
        self.strength = 0.6
        self.grade = "normal"
        self.evidence = {}
        self.status = "confirmed"


class Res:
    def __init__(self, bars, signals):
        self.symbol = bars[0].symbol
        self.bars_raw = bars
        self.signals = signals
        self.zs_list = []


def bars(days=6, start=0):
    out = []
    for i in range(days):
        out.append(
            RawBar(
                symbol="SH600000",
                dt=datetime(2024, 5, 1) + timedelta(days=start + i),
                open=10.0, high=10.0, low=10.0, close=10.0,
                vol=1000.0, amount=1e8, freq="D", idx=i,
            )
        )
    return out


class TestRegistration(unittest.TestCase):
    def test_disabled_by_default(self):
        os.environ.pop(ENV_FLAG, None)
        scheduler = Recorder()
        ids = register_paper_jobs(scheduler)
        self.assertEqual(ids, [])
        self.assertEqual(scheduler.jobs, [])

    def test_enabled_registers_two_jobs(self):
        with TemporaryDirectory() as tmp:
            scheduler = Recorder()
            ids = register_paper_jobs(
                scheduler, ledger_root=tmp, enabled=True,
                provider=lambda: (["fake"], date(2024, 5, 6)),
            )
            self.assertEqual(ids, ["chan_paper_close", "chan_paper_confirm"])
            self.assertEqual(len(scheduler.jobs), 2)
            close_job = scheduler.jobs[0]
            confirm_job = scheduler.jobs[1]
            self.assertEqual(close_job["id"], "chan_paper_close")
            self.assertEqual(confirm_job["id"], "chan_paper_confirm")
            self.assertIn("hour='16'", str(close_job["trigger"]))
            self.assertIn("minute='40'", str(close_job["trigger"]))
            self.assertIn("hour='9'", str(confirm_job["trigger"]))
            self.assertIn("minute='35'", str(confirm_job["trigger"]))

    def test_env_flag_enables(self):
        with TemporaryDirectory() as tmp:
            os.environ[ENV_FLAG] = "1"
            try:
                scheduler = Recorder()
                ids = register_paper_jobs(scheduler, ledger_root=tmp,
                                          provider=lambda: (["fake"], date(2024, 5, 6)))
                self.assertEqual(len(ids), 2)
            finally:
                os.environ.pop(ENV_FLAG, None)


class TestRetry(unittest.TestCase):
    def test_retry_then_success(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("boom")
            return {"status": "ok"}

        self.assertEqual(with_retry(flaky, attempts=3)["status"], "ok")
        self.assertEqual(calls["n"], 3)

    def test_retry_exhausted_raises(self):
        def always_fail():
            raise RuntimeError("down")

        with self.assertRaises(RuntimeError):
            with_retry(always_fail, attempts=2)


class TestLedgerRoundTrip(unittest.TestCase):
    def test_two_day_close_and_confirm(self):
        day0 = date(2024, 5, 1)
        day1 = date(2024, 5, 2)
        b = bars()
        result = Res(b, [Sig(b[0].dt)])
        with TemporaryDirectory() as tmp:
            close = run_close(ledger_root=tmp, provider=lambda: ([result], day0))
            self.assertTrue(close["orders"])
            self.assertTrue(Path(tmp, close["run_id"], f"orders_{day0.isoformat()}.json").exists())

            confirm = run_confirm(
                previous_close=day0, ledger_root=tmp,
                provider=lambda: ([result], day1),
            )
            self.assertTrue(confirm["orders_found"])
            self.assertEqual(confirm["status"], "pass", msg=confirm)
            self.assertTrue(Path(tmp, confirm["run_id"], f"fills_{day1.isoformat()}.json").exists())


if __name__ == "__main__":
    unittest.main()
