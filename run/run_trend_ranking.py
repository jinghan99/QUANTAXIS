"""Build the market trend ranking boards from canonical QFQ daily bars.

Examples::

    /home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
        --as-of 2026-11-25 --dry-run
    /home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
        --as-of 2026-11-25 --write

``--dry-run`` is the default and never writes to MongoDB. ``--write`` creates
the two trend collections/indexes explicitly and stores the ranking.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run._bootstrap import configure_backend


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default="dev", choices=("dev", "prod"))
    parser.add_argument("--database-config", type=Path)
    parser.add_argument("--as-of", dest="as_of", default=None,
                        help="YYYY-MM-DD; defaults to the latest canonical coverage date")
    parser.add_argument("--board-kind", dest="board_kind", default="all",
                        choices=("all", "long_60", "launch_20"))
    parser.add_argument("--workers", type=int, default=4,
                        help="parallel Mongo chunk readers (1..12)")
    parser.add_argument("--force", action="store_true",
                        help="recompute even when a completed run already exists")
    parser.add_argument("--dry-run", action="store_true",
                        help="explicit read-only mode (the default)")
    parser.add_argument("--write", action="store_true",
                        help="persist scores; without it the command is read-only")
    args = parser.parse_args()
    if args.write and args.dry_run:
        parser.error("--dry-run and --write are mutually exclusive")

    configure_backend(args.env, args.database_config)

    from QUANTAXIS.QAFetch.trend.reader import (TrendBarReader,
                                                TrendDataUnavailable)
    from QUANTAXIS.QASU.trend.repository import TrendScoreRepository
    from QUANTAXIS.QAStrategy.trend.contracts import (TrendQueryError,
                                                      TrendUnavailable)
    from QUANTAXIS.QAStrategy.trend.params import PROFILE_ORDER
    from QUANTAXIS.QAStrategy.trend.service import TrendService
    from QUANTAXIS.QAUtil.QASetting import QASETTING

    database = QASETTING.client.quantaxis
    reader = TrendBarReader(database, environment=args.env)
    repository = TrendScoreRepository(database, environment=args.env)
    service = TrendService(reader, repository, environment=args.env,
                           max_workers=args.workers)
    kinds = PROFILE_ORDER if args.board_kind == "all" else (args.board_kind,)
    if args.write and not args.force:
        complete = []
        for kind in kinds:
            done = True
            for pool in ("main", "bj"):
                latest = repository.latest_run(kind, pool)
                if not latest:
                    done = False
                    break
                if args.as_of is not None and latest.get("as_of_date") != args.as_of:
                    done = False
                    break
            if done:
                complete.append(kind)
        if len(complete) == len(kinds):
            print(json.dumps({
                "status": "skipped",
                "reason": "completed trend runs already exist; use --force to overwrite",
                "boards": complete,
            }, ensure_ascii=False, indent=2))
            return 0
    try:
        summary = service.run(
            as_of=args.as_of,
            dry_run=not args.write,
            board_kinds=kinds,
            force=args.force,
        )
    except (TrendDataUnavailable, TrendUnavailable, TrendQueryError) as exc:
        print(json.dumps({"status": "unavailable", "error": str(exc)},
                         ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
