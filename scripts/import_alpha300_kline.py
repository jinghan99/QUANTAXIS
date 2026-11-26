#!/usr/bin/env python
"""Import Alpha300 daily K-lines into ``stock_day`` (dry run by default).

Scope of the recommended batch: 2016-01-04 ~ 2019-12-31, insert-only.  Rows
already present for a trading date are skipped; nothing is overwritten.

The reader/writer modules are loaded by file path because importing
``QUANTAXIS`` initialises QIFI/WebServer code that creates MongoDB indexes.
A dry run therefore performs no database connection and no writes.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run._bootstrap import load_database_uri  # noqa: E402  (safe: no QUANTAXIS import)

DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
PROGRESS_EVERY = 25


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    if spec is None or spec.loader is None:
        raise SystemExit(f'无法加载模块: {relative}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=None,
                        help='Alpha300 根目录；默认取 ALPHA300_ROOT 或 NFS 默认路径')
    parser.add_argument('--start', default='2016-01-04', help='起始交易日 YYYY-MM-DD')
    parser.add_argument('--end', default='2019-12-31', help='结束交易日 YYYY-MM-DD')
    parser.add_argument('--apply', action='store_true', help='实际写入；缺省为 dry-run')
    parser.add_argument('--allow-concurrent', action='store_true',
                        help='已有 running 采集任务时仍允许写入')
    parser.add_argument('--batch-size', type=int, default=2000, help='每次 insert_many 的文档数')
    parser.add_argument('--limit', type=int, default=0, help='只处理前 N 个分区（冒烟用）')
    parser.add_argument('--database-config', type=Path, default=None,
                        help='database.json 路径；缺省读 QA_DATABASE_CONFIG / MONGODB_URI')
    parser.add_argument('--report', type=Path, default=None, help='可选：JSON 回执输出路径')
    args = parser.parse_args(argv)
    for value in (args.start, args.end):
        if not DATE.fullmatch(value):
            parser.error('start/end 必须是 YYYY-MM-DD')
    if args.start > args.end:
        parser.error('start 不能晚于 end')
    if args.batch_size < 1:
        parser.error('batch-size 必须为正')
    if args.limit < 0:
        parser.error('limit 不能为负')
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    reader = load_module('alpha300_kline_reader', 'QUANTAXIS/QAFetch/alpha300/kline.py')
    writer = load_module('alpha300_kline_writer', 'QUANTAXIS/QASU/alpha300/writer.py')

    started = time.time()
    database = None
    repository = None
    if args.apply:
        from pymongo import MongoClient
        uri = load_database_uri(args.database_config)
        client = MongoClient(uri, serverSelectionTimeoutMS=10000, socketTimeoutMS=180000)
        database = client['quantaxis']
        running = database.market_data_tasks.find_one(
            {'status': 'running'}, {'_id': 1, 'phase': 1, 'parameters.period': 1},
            max_time_ms=15000)
        if running and not args.allow_concurrent:
            raise SystemExit(
                '存在运行中的行情任务，导入已中止：'
                f"{running.get('_id')} phase={running.get('phase')} "
                f"period={(running.get('parameters') or {}).get('period')}；"
                '确认并发安全后可加 --allow-concurrent。')
        repository = writer.Alpha300Repository(
            database, collection='stock_day', batch_size=args.batch_size)
        print(f'applying to {database.name}.{repository.collection}', flush=True)

    partitions = reader.partitions(args.root, args.start, args.end)
    if args.limit:
        partitions = partitions[:args.limit]
    print(f'partitions={len(partitions)} {partitions[0].day}..{partitions[-1].day} '
          f'apply={args.apply}', flush=True)

    summary = {
        'status': 'completed', 'mode': 'apply' if args.apply else 'dry-run',
        'started_at': datetime.now(timezone.utc).isoformat(),
        'root': str(args.root or reader.default_root()),
        'range': {'start': args.start, 'end': args.end},
        'collection': 'stock_day' if args.apply else None,
        'partitions': len(partitions), 'dates': [], 'failures': [],
        'rows_read': 0, 'rows_written': 0, 'skipped_existing': 0,
        'duplicate_race': 0, 'skipped_suspended': 0, 'fractional_lots': 0,
    }

    for position, partition in enumerate(partitions, 1):
        try:
            parsed = reader.read_partition(partition)
            item = {'day': parsed.day, 'rows': len(parsed.rows),
                    'skipped_suspended': parsed.skipped_suspended,
                    'fractional_lots': parsed.fractional_lots}
            if repository is not None:
                receipt = repository.insert_missing(parsed.day, parsed.rows)
                summary['rows_written'] += receipt['inserted']
                summary['skipped_existing'] += receipt['skipped_existing']
                summary['duplicate_race'] += receipt['duplicate_race']
                item.update({'inserted': receipt['inserted'],
                             'skipped_existing': receipt['skipped_existing'],
                             'duplicate_race': receipt['duplicate_race'],
                             'sampled': receipt.get('sampled', 0),
                             'count_consistent': receipt['count_consistent']})
            summary['rows_read'] += len(parsed.rows)
            summary['skipped_suspended'] += parsed.skipped_suspended
            summary['fractional_lots'] += parsed.fractional_lots
            summary['dates'].append(item)
        except Exception as exc:  # noqa: BLE001 - receipt must list every failed date
            summary['failures'].append({'day': getattr(partition, 'day', '?'),
                                        'error_type': type(exc).__name__,
                                        'error': str(exc)})
            print(f'[{position}/{len(partitions)}] {partition.day} FAILED '
                  f'{type(exc).__name__}: {exc}', flush=True)
        if position % PROGRESS_EVERY == 0 or position == len(partitions):
            print(f'[{position}/{len(partitions)}] {partition.day} '
                  f'rows={summary["rows_read"]} written={summary["rows_written"]} '
                  f'skipped={summary["skipped_existing"]} '
                  f'failed={len(summary["failures"])}', flush=True)

    summary['finished_at'] = datetime.now(timezone.utc).isoformat()
    summary['elapsed_seconds'] = round(time.time() - started, 2)
    if summary['failures']:
        summary['status'] = 'partial' if summary['rows_written'] else 'failed'
    print(json.dumps({key: summary[key] for key in
                      ('status', 'mode', 'partitions', 'rows_read', 'rows_written',
                       'skipped_existing', 'duplicate_race', 'skipped_suspended',
                       'fractional_lots', 'elapsed_seconds')},
                     ensure_ascii=False), flush=True)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                               encoding='utf-8')
        print(f'report={args.report}', flush=True)
    return 0 if not summary['failures'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
