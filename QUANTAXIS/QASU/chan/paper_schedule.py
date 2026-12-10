"""D3：模拟盘收盘/开盘作业调度（本地 JSON 台账，默认关闭）。

设计
----
- **默认不注册**：只有环境变量 ``QA_CHAN_PAPER=1`` 时才向调度器注册任务；
- 任务与 ``paper_job.close_job/confirm_job`` 共用同一撮合引擎，不重复实现；
- 失败重试 3 次并写日志（``logging``），不吞异常；
- 台账目录默认 ``~/.local/share/quantaxis-local/chan_paper``（本地 JSON，不写数据库）。

调度时间（Asia/Shanghai）：
- 16:40 收盘作业：生成次日委托；
- 次日 09:35 确认作业：核对成交与委托。
"""
from __future__ import annotations

import logging
import os
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from ...QAStrategy.chan.paper_job import close_job, confirm_job
from ...QAStrategy.chan.profiles import trading_params, tuned_portfolio

__all__ = [
    "ENV_FLAG",
    "DEFAULT_LEDGER",
    "run_close",
    "run_confirm",
    "register_paper_jobs",
    "with_retry",
]

ENV_FLAG = "QA_CHAN_PAPER"
DEFAULT_LEDGER = Path.home() / ".local/share/quantaxis-local/chan_paper"
DEFAULT_SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]

LOGGER = logging.getLogger("quantaxis.chan.paper")


def _default_provider(symbols: Optional[Sequence[str]] = None):
    """真实数据读取：最后完整交易日 + 近 2 年日线（只读）。"""
    from ...QAIndicator.chan.engine import analyze
    from ...QAFetch.chan.loader import DailyBarLoader, market_of

    codes = list(symbols or DEFAULT_SYMBOLS)
    loader = DailyBarLoader()
    try:
        as_of = date.fromisoformat(loader.latest_complete_trade_date())
        start = as_of.replace(year=as_of.year - 2).isoformat()
        batch = loader.load_batch(
            [(market_of(code), code) for code in codes], start, as_of.isoformat()
        )
    finally:
        loader.close()

    params = trading_params()
    results = []
    for code in codes:
        symbol = f"{market_of(code)}{code}"
        bars = batch.get(symbol)
        if not bars or len(bars) < 250:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results.append(analyze(bars, params, symbol=symbol, freq="D"))
    return results, as_of


def with_retry(func: Callable[[], dict], attempts: int = 3, label: str = "job") -> dict:
    """失败重试 ``attempts`` 次；最终仍失败则抛最后一个异常（不吞）。"""
    last_error: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except Exception as exc:  # noqa: BLE001 - 记录后重试
            last_error = exc
            LOGGER.warning("%s 第 %d/%d 次失败：%s", label, attempt, attempts, exc)
    raise last_error  # type: ignore[misc]


def paper_store_enabled() -> bool:
    """是否把台账写入 MongoDB ``chan_paper_*``（``QA_CHAN_PAPER_STORE=1``，默认关）。"""
    return os.environ.get("QA_CHAN_PAPER_STORE", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def build_store(environment: Optional[str] = None):
    """按项目数据库配置构造台账存储（懒连接，只在启用时调用）。"""
    from ...QAUtil.QASetting import QASETTING
    from .paper_store import PaperLedgerStore

    from ...QAUtil.runtime_env import current_environment

    env = environment or current_environment()
    return PaperLedgerStore(QASETTING.client.quantaxis, environment=env)


def paper_resume_enabled() -> bool:
    """是否按上一份账户快照续跑（``QA_PAPER_RESUME=1``，默认关）。"""
    import os

    return os.environ.get("QA_PAPER_RESUME", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def run_close(
    ledger_root: Optional[Path | str] = None,
    provider: Optional[Callable[[], tuple]] = None,
) -> dict:
    """16:40 收盘作业：生成次日委托并写入台账。"""
    provider = provider or _default_provider
    results, as_of = provider()
    payload = close_job(
        results, tuned_portfolio(), as_of, ledger_root or DEFAULT_LEDGER,
        resume=paper_resume_enabled(),
        store=build_store() if paper_store_enabled() else None,
    )
    LOGGER.info(
        "paper close as_of=%s orders=%d run_id=%s",
        as_of.isoformat(), len(payload["orders"]), payload["run_id"],
    )
    return payload


def run_confirm(
    previous_close: Optional[date] = None,
    ledger_root: Optional[Path | str] = None,
    provider: Optional[Callable[[], tuple]] = None,
) -> dict:
    """次日 09:35 确认作业：核对成交与昨日委托。"""
    provider = provider or _default_provider
    results, as_of = provider()
    previous = previous_close
    if previous is None:
        previous = date.fromordinal(as_of.toordinal() - 1)
    payload = confirm_job(
        results, tuned_portfolio(), as_of, previous, ledger_root or DEFAULT_LEDGER,
        store=build_store() if paper_store_enabled() else None,
    )
    LOGGER.info(
        "paper confirm as_of=%s expected=%s executed=%s status=%s",
        as_of.isoformat(), payload["expected"], payload["executed"], payload["status"],
    )
    return payload


def _run_close_job(ledger_root=None, provider=None):
    """调度入口：模块级函数（可被 APScheduler 序列化）。"""
    return with_retry(lambda: run_close(ledger_root, provider), 3, "chan_paper_close")


def _run_confirm_job(ledger_root=None, provider=None):
    return with_retry(lambda: run_confirm(None, ledger_root, provider), 3, "chan_paper_confirm")


def register_paper_jobs(
    scheduler,
    ledger_root: Optional[Path | str] = None,
    provider: Optional[Callable[[], tuple]] = None,
    enabled: Optional[bool] = None,
) -> List[str]:
    """注册 16:40 / 09:35 两个任务；默认关闭（``QA_CHAN_PAPER != 1``）。"""
    if enabled is None:
        enabled = os.environ.get(ENV_FLAG, "").strip() == "1"
    if not enabled:
        LOGGER.info("缠论模拟盘调度未启用（设置 %s=1 后重启生效）", ENV_FLAG)
        return []

    from apscheduler.triggers.cron import CronTrigger

    root = Path(ledger_root or DEFAULT_LEDGER)
    root.mkdir(parents=True, exist_ok=True)

    scheduler.add_job(
        _run_close_job,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=40, timezone="Asia/Shanghai"),
        id="chan_paper_close",
        replace_existing=True,
        args=[str(root), provider],
    )
    scheduler.add_job(
        _run_confirm_job,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=35, timezone="Asia/Shanghai"),
        id="chan_paper_confirm",
        replace_existing=True,
        args=[str(root), provider],
    )
    return ["chan_paper_close", "chan_paper_confirm"]
