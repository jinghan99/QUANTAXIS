"""RAW vs QFQ 对账（只读）：同证券/日期逐字段比较，输出差异。

用法：
    python doc/chan/cases/reconcile_basis.py --security SH:601899 \
        --start 2024-11-25 --end 2026-11-23
"""
from __future__ import annotations

import argparse
import json
import pathlib

CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security", default="SH:601899")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    args = parser.parse_args()

    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    db = client[config.get("database", "quantaxis")]
    market, code = args.security.split(":")
    try:
        raw = {row["date"]: row for row in db.stock_day.find(
            {"market": market, "code": code,
             "date": {"$gte": args.start, "$lte": args.end}},
            {"_id": 0, "date": 1, "open": 1, "high": 1, "low": 1, "close": 1})}
        qfq = {row["date"]: row for row in db.stock_day_qfq.find(
            {"snapshot_id": "dev-qfq-canonical", "market": market, "code": code,
             "date": {"$gte": args.start, "$lte": args.end}},
            {"_id": 0, "date": 1, "open": 1, "high": 1, "low": 1, "close": 1, "adj": 1})}
    finally:
        client.close()

    dates = sorted(set(raw) & set(qfq))
    rows = []
    worst = 0.0
    for day in dates:
        ratio = qfq[day]["close"] / raw[day]["close"] if raw[day]["close"] else None
        error = abs(ratio - qfq[day]["adj"]) if ratio is not None else None
        if error is not None:
            worst = max(worst, error)
        rows.append({"date": day, "raw_close": raw[day]["close"],
                     "qfq_close": qfq[day]["close"],
                     "qfq_adj": qfq[day].get("adj"),
                     "ratio": None if ratio is None else round(ratio, 8)})
    raw_high = max(raw.values(), key=lambda row: row["high"]) if raw else None
    qfq_high = max(qfq.values(), key=lambda row: row["high"]) if qfq else None
    print(json.dumps({
        "security": args.security,
        "window": [args.start, args.end],
        "common_days": len(dates),
        "raw_only": len(set(raw) - set(qfq)),
        "qfq_only": len(set(qfq) - set(raw)),
        "max_abs_ratio_minus_adj": round(worst, 12),
        "raw_max_high": None if raw_high is None else {
            "date": raw_high["date"], "high": raw_high["high"]},
        "qfq_max_high": None if qfq_high is None else {
            "date": qfq_high["date"], "high": round(qfq_high["high"], 6)},
        "sample": rows[:3] + rows[-3:],
    }, ensure_ascii=False, indent=2))
    return 0 if dates else 1


if __name__ == "__main__":
    raise SystemExit(main())
