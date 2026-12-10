"""Start the QUANTAXIS API with the same command on Windows and Linux."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run._bootstrap import configure_backend, configure_console, validate_port


def preserve_reload_arguments(arguments: list[str]) -> None:
    """Restore launcher options before Tornado constructs its replacement process."""
    from tornado.autoreload import add_reload_hook
    original = list(arguments)

    def restore() -> None:
        sys.argv = original.copy()

    add_reload_hook(restore)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', choices=('dev', 'prod'), default=os.getenv('QUANTAXIS_ENV', 'dev'))
    parser.add_argument('--host', '--address', dest='host', default='127.0.0.1')
    parser.add_argument('--port', type=validate_port, default=18089)
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--enable-collection', dest='enable_collection', action='store_true',
                        default=None,
                        help='Enable collection API and explicitly initialize its MongoDB indexes. '
                             'Defaults to on in dev so the daily funnel refresh is scheduled.')
    parser.add_argument('--disable-collection', dest='enable_collection', action='store_false',
                        help='Disable collection API, daily jobs and the funnel daily scan.')
    parser.add_argument('--autoreload', action='store_true',
                        help='Enable Tornado autoreload in dev. Long strategy scans require it to stay off.')
    parser.add_argument('--no-autoreload', action='store_true',
                        help='Compatibility flag; dev autoreload is off by default.')
    args = parser.parse_args()
    if args.enable_collection is None:
        args.enable_collection = args.env == 'dev'
    os.environ['QUANTAXIS_AUTORELOAD'] = '1' if args.autoreload else '0'
    configure_console()
    configure_backend(args.env, args.database_config)
    # Configuration is applied before importing modules with database side effects.
    from QUANTAXIS.QAUtil.runtime_env import set_environment
    set_environment(args.env)
    from QUANTAXIS.QAWebServer import server
    from QUANTAXIS.QASU.desk.account_repository import AccountRepository
    from QUANTAXIS.QASU.desk.board_repository import BoardRepository
    from QUANTAXIS.QASU.desk.market_repository import MarketRepository
    from QUANTAXIS.QAFetch.trend.reader import TrendBarReader
    from QUANTAXIS.QASU.trend.repository import TrendScoreRepository
    from QUANTAXIS.QAStrategy.trend.service import TrendService
    from QUANTAXIS.QAWebServer.desk.handlers import desk_routes
    from QUANTAXIS.QAWebServer.strategies import MOUNTED, mount_strategies
    from QUANTAXIS.QAUtil.QASetting import QASETTING
    client = QASETTING.client
    database = client.quantaxis
    realtime_database = client.QAREALTIME
    trend_service = TrendService(
        TrendBarReader(database, environment=args.env),
        TrendScoreRepository(database, environment=args.env),
        environment=args.env,
    )
    server.handlers.extend(desk_routes(MarketRepository(database, environment=args.env),
                                       AccountRepository(database, realtime_database, environment=args.env),
                                       trend_service=trend_service,
                                       board_repository=BoardRepository(database, environment=args.env)))
    # 信号消息中心：新增 signal_* 集合，写入只发生在投递任务/用户点击时。
    from QUANTAXIS.QAFetch.signals.inputs import SignalsInputSource
    from QUANTAXIS.QASU.signals.repository import SignalRepository
    from QUANTAXIS.QAStrategy.chan.signals import ChanSignalAnalyzer
    from QUANTAXIS.QAStrategy.signals.service import SignalDeliveryService
    from QUANTAXIS.QAWebServer.signals.handlers import signal_routes
    signal_repository = SignalRepository(database, environment=args.env)
    signal_repository.initialize()
    signal_inputs = SignalsInputSource(database, realtime_database, environment=args.env)
    signal_service = SignalDeliveryService(
        signal_inputs, signal_repository, environment=args.env,
        chan_analyzer=ChanSignalAnalyzer(environment=args.env))
    signal_handlers = signal_routes(signal_service, signal_repository, signal_inputs)
    server.handlers.extend(signal_handlers)
    print(f'Signal message center: {len(signal_handlers)} routes, '
          f'collections signal_messages/signal_settings/signal_deliveries', flush=True)
    strategy_closers = []
    if args.env == 'dev':
        # Strategy repositories are currently dev-bound; prod mounting needs a separate review.
        strategy_routes, strategy_closers, strategy_status = mount_strategies(database)
        server.handlers.extend(strategy_routes)
        for status in strategy_status:
            detail = 'mounted' if status['mounted'] else f"unavailable: {status['error']}"
            print(f"Strategy adapter {status['id']}: {detail}", flush=True)
    manager = None
    funnel_bar_manager = None
    job_setup = None
    if args.enable_collection:
        from QUANTAXIS.QASU.collection_repository import CollectionRepository
        from QUANTAXIS.QASU.daily_collection import DailyCollectionManager
        from QUANTAXIS.QASU.funnel.bar_collection import (
            FunnelBarManager, FunnelBarRepository)
        from QUANTAXIS.QAWebServer.collectionhandler import collection_routes
        from pymongo import MongoClient
        collection_timeout = int(os.getenv('QA_COLLECTION_MONGO_TIMEOUT_MS', '30000'))
        collection_client = MongoClient(
            QASETTING.mongo_uri,
            serverSelectionTimeoutMS=10000,
            connectTimeoutMS=10000,
            socketTimeoutMS=collection_timeout,
            retryWrites=True,
        )
        collection_database = collection_client.quantaxis
        repository = CollectionRepository(collection_database)
        repository.initialize()
        from QUANTAXIS.QASU.qfq_canonical import CanonicalQFQRepository
        CanonicalQFQRepository(collection_database, environment=args.env).initialize()
        manager = DailyCollectionManager(repository, Path(__file__).resolve().parents[1] / 'samples/collection', args.env)
        try:
            # 启动只标记中断任务；补修会写库，默认关闭，需 QA_STARTUP_AUTO_REPAIR=1 显式开启。
            auto_repair = (os.getenv('QA_STARTUP_AUTO_REPAIR') or '0').strip().lower() in ('1', 'true', 'yes', 'on')
            recovery = manager.recover_orphans(auto_repair=auto_repair)
            print(f"Collection orphan recovery: checked={recovery.get('checked', 0)} "
                  f"recovered={len(recovery.get('recovered', []))} "
                  f"skipped={len(recovery.get('skipped', []))} "
                  f"failed={len(recovery.get('failed', []))} "
                  f"repairs={len(recovery.get('repairs', []))}", flush=True)
            for task_id in recovery.get('recovered', []):
                print(f"  interrupted stale task: {task_id}", flush=True)
            for repair in recovery.get('repairs', []):
                print(f"  auto-repair queued: {repair['child']} (parent {repair['parent']})", flush=True)
        except Exception as exc:
            print(f"Collection orphan recovery failed: {type(exc).__name__}: {exc}", flush=True)
        server.handlers.extend(collection_routes(manager))
        funnel_bar_repository = FunnelBarRepository(database)
        funnel_bar_repository.initialize()
        funnel_bar_manager = FunnelBarManager(
            funnel_bar_repository,
            Path(__file__).resolve().parents[1] / 'samples/funnel/collection',
            args.env)
        # With --enable-collection the daily jobs are on by default; an explicit
        # QA_ENABLE_DAILY_COLLECTION_JOB=0 remains a supported opt-out.
        collection_flag = (os.getenv('QA_ENABLE_DAILY_COLLECTION_JOB') or '1').strip().lower()
        daily_job_enabled = collection_flag not in ('0', 'false', 'no', 'off')
        from QUANTAXIS.QASU.daily_schedule import (
            attach_funnel_bar_manager, register_daily_collection,
            register_dragon_scan,
            register_intraday_pool_collection, register_signal_delivery,
            register_trend_scores, register_vpa_scan, register_trading_calendar,
            unregister_daily_collection)
        attach_funnel_bar_manager(funnel_bar_manager)
        vpa_mounted = MOUNTED.get('vpa') or {}
        vpa_scanner = vpa_mounted.get('scanner')
        dragon_scanner = (MOUNTED.get('dragon') or {}).get('scanner')
        dragon_flag = (os.getenv('QA_ENABLE_DRAGON_SCAN_JOB') or '1').strip().lower()
        dragon_job_enabled = dragon_flag not in ('0', 'false', 'no', 'off')
        trend_flag = (os.getenv('QA_ENABLE_TREND_RANKING_JOB') or '1').strip().lower()
        trend_job_enabled = trend_flag not in ('0', 'false', 'no', 'off')

        intraday_flag = (os.getenv('QA_INTRADAY_POOL') or '1').strip().lower()
        intraday_pool_enabled = intraday_flag not in ('0', 'false', 'no', 'off')

        def job_setup(scheduler, collection_manager=manager, enabled=daily_job_enabled,
                      scanner=vpa_scanner, trend_on=trend_job_enabled,
                      database=database, realtime=realtime_database,
                      intraday_on=intraday_pool_enabled, environment=args.env,
                      dragon=dragon_scanner, dragon_on=dragon_job_enabled):
            # The project calendar is base infrastructure and stays registered
            # even when the heavier daily collection jobs are disabled.
            register_trading_calendar(scheduler, collection_manager)
            if enabled:
                register_daily_collection(scheduler, collection_manager)
                if intraday_on:
                    from QUANTAXIS.QASU.desk.intraday_pool import IntradayPool

                    pool = IntradayPool(
                        database, realtime,
                        limit=int(os.getenv('QA_INTRADAY_POOL_LIMIT', '50')),
                        environment=environment)
                    register_intraday_pool_collection(scheduler, collection_manager, pool)
                    print(f'Intraday watch-pool enabled: 5-minute collection every 5 min '
                          f'in session (holdings+watchlist+funnel, limit={pool.limit}).',
                          flush=True)
                register_signal_delivery(scheduler, signal_service)
                if scanner is not None:
                    register_vpa_scan(scheduler, scanner)
                    print('VPA scan jobs enabled: daily 20:00-23:59 and 60-minute '
                          '15:00-23:59 every 30 min after the matching collection.', flush=True)
                if dragon_on and dragon is not None:
                    register_dragon_scan(scheduler, dragon)
                    print('Dragon scan job enabled: weekdays 18:15/18:45-23:45 every 30 min '
                          'after market collection; skips when as_of already completed.',
                          flush=True)
                if trend_on:
                    register_trend_scores(scheduler, trend_service)
                    print('Trend ranking job enabled: 18:00-23:59 every 30 min after '
                          'the daily collection and canonical QFQ readiness checks.', flush=True)
                print('Period collection jobs enabled: daily 16:10, hourly 15:10, '
                      'weekly 15:20 weekdays Asia/Shanghai; minute bars are manual only. '
                      'Calendar 08:35, funnel bars 16:45, board 16:20, benchmark 16:25, '
                      'financial 16:30, PIT audit 17:30, funnel scan 17:00-23:30 '
                      'every 30 min, backtest 19:30, held 15/30/60 bars every 15 min '
                      'in session, position monitor 17:45, signal delivery 18:20 and 21:40, '
                      'trend ranking 18:00-23:59 every 30 min',
                      flush=True)
            elif unregister_daily_collection(scheduler, include_calendar=False):
                print('Daily collection job flag is off; removed non-calendar jobs; '
                      'trading calendar remains at 08:35.', flush=True)
            else:
                print('Trading calendar job enabled: weekdays 08:35 Asia/Shanghai.',
                      flush=True)
            # 缠论模拟盘调度：默认关闭，只有 QA_CHAN_PAPER=1 才注册
            try:
                from QUANTAXIS.QASU.chan.paper_schedule import register_paper_jobs

                paper_jobs = register_paper_jobs(scheduler)
                if paper_jobs:
                    print(f'Chan paper jobs enabled: {paper_jobs} (local ledger)', flush=True)
            except Exception as exc:  # noqa: BLE001 - 调度接线失败不阻塞启动
                print(f'Chan paper jobs skipped: {type(exc).__name__}: {exc}', flush=True)

    preserve_reload_arguments(sys.argv)
    sys.argv = [sys.argv[0], '--address=' + args.host, '--port=' + str(args.port)]
    print(f'QUANTAXIS {args.env} API: http://{args.host}:{args.port}; MongoDB: 192.168.1.35:27017', flush=True)
    try:
        server.main(job_setup=job_setup)
    finally:
        if manager:
            manager.close()
        if funnel_bar_manager:
            funnel_bar_manager.close()
        for strategy_id, close in strategy_closers:
            try:
                close()
            except Exception as exc:
                print(f'Strategy adapter {strategy_id} close failed: {exc}', flush=True)


if __name__ == '__main__':
    main()
