"""漏斗看门狗：刚刷新心跳的活动运行不得在同一次 tick 内被判死。"""
from __future__ import annotations

import unittest
from concurrent.futures import Future

from run._funnel_packages import component, load_funnel_packages

PACKAGES = load_funnel_packages()
TASKS = component(PACKAGES, 'QAStrategy', 'tasks')


class FakeRepository:
    def __init__(self) -> None:
        self.heartbeats: list[tuple[str, str]] = []
        self.expiries: list[dict] = []

    def heartbeat(self, run_id: str, instance_id: str) -> None:
        self.heartbeats.append((run_id, instance_id))

    def expire_stale(self, max_age_seconds: int, *, reason: str,
                     exclude_instance: str | None = None,
                     exclude_run: str | None = None) -> int:
        self.expiries.append({'max_age': max_age_seconds, 'reason': reason,
                              'exclude_instance': exclude_instance,
                              'exclude_run': exclude_run})
        return 0


def make_manager(repository):
    return TASKS.FunnelTaskManager(repository, inputs=object(),
                                   parameters=object(), scanner=object())


class WatchdogTests(unittest.TestCase):
    def test_active_run_is_heartbeated_and_excluded_from_expiry(self) -> None:
        repository = FakeRepository()
        manager = make_manager(repository)
        manager._active_run = 'run-active'
        manager._futures['run-active'] = Future()  # 仍在执行
        manager._watchdog_tick()
        self.assertEqual(repository.heartbeats, [('run-active', manager.instance_id)])
        self.assertEqual(len(repository.expiries), 1)
        self.assertEqual(repository.expiries[0]['exclude_run'], 'run-active')
        self.assertEqual(repository.expiries[0]['max_age'], manager.stale_seconds)

    def test_finished_future_is_not_heartbeated_and_can_expire(self) -> None:
        repository = FakeRepository()
        manager = make_manager(repository)
        manager._active_run = 'run-finished'
        future = Future()
        future.set_result(None)
        manager._futures['run-finished'] = future
        manager._watchdog_tick()
        self.assertEqual(repository.heartbeats, [])
        self.assertIsNone(repository.expiries[0]['exclude_run'])

    def test_heartbeat_threshold_is_wider_than_load_progress_interval(self) -> None:
        # 加载阶段每 10 只证券回调一次；即使单次读取数秒，也不应超过 stale 阈值。
        self.assertGreaterEqual(TASKS.STALE_SECONDS, TASKS.HEARTBEAT_SECONDS * 2)


if __name__ == '__main__':
    unittest.main()
