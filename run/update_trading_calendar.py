"""Explicit project-level migration of the complete A-share trading calendar into MongoDB.

Examples:
  # Validate all years only (no Mongo write)
  python run/update_trading_calendar.py --source-db E:/PycharmProjects/thousand-stock-strategies/backend/data/sqlite/trading_calendar.db

  # Write all migrated dates (1990+) and verify Mongo readback
  python run/update_trading_calendar.py --source-db ... --start-year 1990 --end-year 2026 --write

No JSON calendar files are written.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "QUANTAXIS" / "QAFetch"))



def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate the full A-share calendar into MongoDB")
    parser.add_argument("--source-db", type=str, default=None,
                        help="migrated trading_days SQLite path; omit to use AKShare")
    parser.add_argument("--database-config", type=str, default=None,
                        help="MongoDB database.json; defaults to the runtime configuration")
    parser.add_argument("--start-year", type=int, default=1990)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--write", action="store_true",
                        help="write Mongo collections after every year validates")
    args = parser.parse_args()

    from run._bootstrap import configure_backend
    configure_backend('dev', Path(args.database_config) if args.database_config else None)
    from QUANTAXIS.QAFetch.trading_calendar_refresh import (
        OFFICIAL_SNAPSHOTS, build_snapshot, fetch_akshare_trade_dates,
        read_sqlite_trade_dates,
    )

    if args.source_db:
        dates = read_sqlite_trade_dates(args.source_db)
        source_kind = "sqlite_trading_days"
    else:
        dates = fetch_akshare_trade_dates()
        source_kind = "akshare_tool_trade_date_hist_sina"
    dates = sorted({value for value in dates
                    if args.start_year <= int(value[:4]) <= args.end_year})
    if not dates:
        raise SystemExit("no trade dates in the requested year range")

    years = sorted({int(value[:4]) for value in dates})
    stamp = datetime.now(timezone.utc)
    for year in years:
        build_snapshot(year, dates, source_kind=source_kind, retrieved_at=stamp)
    summary = {
        "status": "validated_only" if not args.write else "writing",
        "source_kind": source_kind,
        "years": years,
        "trading_days": len(dates),
        "first_date": dates[0],
        "last_date": dates[-1],
        "official_years": [year for year in years if year in OFFICIAL_SNAPSHOTS],
    }
    if not args.write:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    from pymongo import MongoClient
    from run._bootstrap import load_database_uri
    from QUANTAXIS.QASU.trading_calendar import TradingCalendarRepository

    config = Path(args.database_config) if args.database_config else None
    client = MongoClient(load_database_uri(config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000)
    try:
        repository = TradingCalendarRepository(client["quantaxis"])
        result = repository.save_trade_dates(dates, source_kind=source_kind)
    finally:
        client.close()
    summary.update(result)
    summary["status"] = "written"
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
