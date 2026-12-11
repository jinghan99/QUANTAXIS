"""只读预热：把最近 N 个交易日的行情页读入 WiredTiger/OS 缓存。

背景（2026-12-11 实测，同一台 NAS）：
- 单日 5561 条冷读 70.11s，热读 0.24s；
- 逐日随机读 121 docs/s，按日期区间排序流式读 1641 docs/s（13.5x）。

用法：
    .venv/bin/python run/warm_read_cache.py --days 30
    .venv/bin/python run/warm_read_cache.py --days 30 --collection stock_day_qfq

只读，不写任何集合。退出码 0 表示预热完成；1 表示失败；2 表示环境不可用。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run._bootstrap import configure_backend  # noqa: E402

PROJECTIONS = {
    "stock_day": {"_id": 0, "market": 1, "code": 1, "security_id": 1, "date": 1,
                  "open": 1, "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1},
    "stock_day_qfq": {"_id": 0, "snapshot_id": 1, "market": 1, "code": 1,
                      "security_id": 1, "date": 1, "open": 1, "high": 1,
                      "low": 1, "close": 1, "vol": 1, "amount": 1},
}
CHUNK_DAYS = 5


def warm(db, collection: str, days: list[str], timeout_ms: int,
         chunk_days: int = CHUNK_DAYS, query_extra: dict | None = None) -> dict:
    projection = PROJECTIONS[collection]
    total_rows = 0
    started = time.time()
    chunks = []
    step = max(1, chunk_days)
    for index in range(0, len(days), step):
        window = days[index:index + step]
        chunk_started = time.time()
        rows = 0
        query = {"date": {"$gte": window[0], "$lte": window[-1]}}
        if query_extra:
            query.update(query_extra)
        cursor = db[collection].find(
            query, projection, max_time_ms=timeout_ms).sort("date", 1)
        for _ in cursor:
            rows += 1
        elapsed = time.time() - chunk_started
        chunks.append({"from": window[0], "to": window[-1], "rows": rows,
                       "seconds": round(elapsed, 2),
                       "docs_per_second": round(rows / elapsed, 0) if elapsed else None})
        total_rows += rows
    elapsed = time.time() - started
    return {
        "collection": collection,
        "days": len(days),
        "rows": total_rows,
        "seconds": round(elapsed, 2),
        "docs_per_second": round(total_rows / elapsed, 0) if elapsed else None,
        "chunks": chunks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="只读预热行情缓存")
    parser.add_argument("--database-config", default="/vol2/1000/docker/mongodb/client.json")
    parser.add_argument("--env", default="dev", choices=("dev", "prod"))
    parser.add_argument("--days", type=int, default=30, help="预热最近 N 个交易日")
    parser.add_argument("--collection", default="stock_day",
                        choices=("stock_day", "stock_day_qfq"))
    parser.add_argument("--repeat", type=int, default=2, help="重复次数（第 2 次应显著更快）")
    parser.add_argument("--snapshot-id", default=None,
                        help="仅预热指定快照（qfq 集合有多个快照，回测读 canonical）")
    parser.add_argument("--chunk-days", type=int, default=CHUNK_DAYS,
                        help="每块交易日数；冷读时大块顺序扫描更快（如 40）")
    parser.add_argument("--timeout-ms", type=int, default=300_000)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    try:
        configure_backend(args.env, Path(args.database_config))
        from QUANTAXIS.QAUtil.QASetting import QASETTING
        from QUANTAXIS.QAUtil.runtime_env import set_environment

        set_environment(args.env)
        db = QASETTING.client.quantaxis
        trading = sorted(db.stock_day.distinct("date"))
        if not trading:
            print(json.dumps({"status": "unavailable", "reason": "stock_day 无交易日"},
                             ensure_ascii=False))
            return 2
        days = trading[-max(1, args.days):]
        extra = {"snapshot_id": args.snapshot_id} if args.snapshot_id else None
        runs = [warm(db, args.collection, days, args.timeout_ms, args.chunk_days, extra)
                for _ in range(max(1, args.repeat))]
        report = {"status": "ok", "window": {"from": days[0], "to": days[-1]},
                  "runs": runs}
        if len(runs) > 1 and runs[0]["docs_per_second"] and runs[1]["docs_per_second"]:
            report["speedup_second_run"] = round(
                runs[1]["docs_per_second"] / runs[0]["docs_per_second"], 2)
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI 入口，失败要可诊断
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__,
                          "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
