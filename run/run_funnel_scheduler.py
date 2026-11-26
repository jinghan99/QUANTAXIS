"""Dedicated funnel/daily data scheduler (no web server).

Registers the same five weekday cron jobs as the backend collection mode,
attaches the process-local collection managers and blocks. The entry is opt-in
and does not start Tornado, the frontend or any PG connection.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import logging
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHANGHAI = ZoneInfo('Asia/Shanghai')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', choices=('dev', 'prod'), default='dev')
    parser.add_argument('--database-config', type=Path)
    parser.add_argument('--evidence-root', type=Path,
                        default=ROOT / 'samples/collection')
    parser.add_argument('--funnel-evidence-root', type=Path,
                        default=ROOT / 'samples/funnel/collection')
    parser.add_argument('--verification-job',
                        choices=('none', 'benchmark', 'board', 'financial',
                                 'bars', 'funnel_bars'), default='none')
    parser.add_argument('--verification-delay', type=int, default=15)
    parser.add_argument('--run-seconds', type=int, default=0,
                        help='0=run until stopped; otherwise stop after N seconds')
    parser.add_argument('--no-initialize', action='store_true')
    parser.add_argument('--log-level', default='INFO')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from run._bootstrap import configure_backend, configure_console
    configure_console()
    configure_backend(args.env, args.database_config)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format='%(asctime)s %(levelname)s %(name)s %(message)s')
    logging.getLogger('apscheduler.executors.default').setLevel(logging.INFO)

    from apscheduler.schedulers.blocking import BlockingScheduler
    from QUANTAXIS.QASU.collection_repository import CollectionRepository
    from QUANTAXIS.QASU.daily_collection import DailyCollectionManager
    from QUANTAXIS.QASU.daily_schedule import (
        attach_funnel_bar_manager, register_daily_collection,
        submit_daily_collection, submit_funnel_benchmark,
        submit_funnel_board_data, submit_funnel_bars,
        submit_funnel_financial,
    )
    from QUANTAXIS.QASU.funnel.bar_collection import (
        FunnelBarManager, FunnelBarRepository,
    )
    from QUANTAXIS.QAUtil.QASetting import QASETTING

    database = QASETTING.client.quantaxis
    repository = CollectionRepository(database)
    if not args.no_initialize:
        repository.initialize()
    manager = DailyCollectionManager(repository, args.evidence_root, args.env)
    bar_repository = FunnelBarRepository(database)
    if not args.no_initialize:
        bar_repository.initialize()
    bar_manager = FunnelBarManager(bar_repository, args.funnel_evidence_root,
                                   args.env)
    attach_funnel_bar_manager(bar_manager)
    scheduler = BlockingScheduler(timezone='Asia/Shanghai')
    register_daily_collection(scheduler, manager)
    if args.verification_job != 'none':
        functions = {
            'benchmark': submit_funnel_benchmark,
            'board': submit_funnel_board_data,
            'financial': submit_funnel_financial,
            'bars': submit_daily_collection,
            'funnel_bars': submit_funnel_bars,
        }
        run_at = datetime.now(SHANGHAI) + timedelta(
            seconds=max(1, args.verification_delay))
        scheduler.add_job(
            functions[args.verification_job], 'date', run_date=run_at,
            id='scheduler_verification_' + args.verification_job,
            name='scheduler verification ' + args.verification_job,
            replace_existing=True, misfire_grace_time=300)
        print(f'[scheduler] verification {args.verification_job} at {run_at.isoformat()}',
              flush=True)
    for job in scheduler.get_jobs():
        print(f'[scheduler] job={job.id} trigger={job.trigger}', flush=True)
    print(f'[scheduler] started env={args.env} pid={__import__("os").getpid()}', flush=True)
    timer = None
    if args.run_seconds and args.run_seconds > 0:
        import threading
        timer = threading.Timer(args.run_seconds,
                                lambda: scheduler.shutdown(wait=False))
        timer.daemon = True
        timer.start()
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print('[scheduler] stopping', flush=True)
    finally:
        if timer is not None:
            timer.cancel()
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass
        manager.close()
        bar_manager.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
