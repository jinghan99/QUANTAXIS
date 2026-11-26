"""ChanVPA 单股只读分析入口（Phase 1：B2）。

只读行情与日历，不写数据库、不下单、不启动调度。

用法：
    /home/jinghan/.venvs/quantaxis/bin/python run/analyze_chanvpa.py \
        --security SH:600000 --window-days 730

    # 指定分析日（必须为已采集完整的交易日）
    ... --security SZ:000858 --as-of 2026-11-16
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[1]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAData", "QUANTAXIS/QAData"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    if _name not in sys.modules:
        _module = types.ModuleType(_name)
        _module.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = _module

from QUANTAXIS.QAData.chanvpa.bars import ChanVpaBarsError  # noqa: E402
from QUANTAXIS.QAData.vpa.contracts import InputUnavailable  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAFetch.chanvpa.inputs import ChanVpaInputSource  # noqa: E402
from QUANTAXIS.QAFetch.trading_calendar import CalendarUnavailable  # noqa: E402
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.contracts import make_context  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.insight import build_insight  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.strategy import (  # noqa: E402
    ChanVpaStrategy,
    analysis_payload,
)
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters  # noqa: E402

CODE_VERSION = "chanvpa-phase1-b2"
CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"


def _database():
    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    return client, client[config.get("database", "quantaxis")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security", required=True, help="如 SH:600000")
    parser.add_argument("--as-of", default=None, help="分析日；默认最新完整交易日")
    parser.add_argument("--window-days", type=int, default=None, help="回看自然日")
    parser.add_argument("--signals-only", action="store_true", help="只输出信号数组")
    parser.add_argument("--insight", action="store_true", help="附带洞察四区块")
    args = parser.parse_args()

    params = ChanVpaParams.load()
    if args.window_days is not None:
        params = params.replace(analysis_window_days=args.window_days)
        params.validate()

    client, database = _database()
    latest_complete: date | None = None
    try:
        loader = DailyBarLoader(collection=database.stock_day)
        latest_complete = date.fromisoformat(loader.latest_complete_trade_date())
        end = args.as_of or latest_complete.isoformat()
        start = (date.fromisoformat(end) - timedelta(days=params.analysis_window_days)).isoformat()
        loaded = ChanVpaInputSource(database).load(args.security, start, end)
        context = make_context(loaded, code_version=CODE_VERSION)
        analysis = ChanVpaStrategy(
            params=params,
            vpa_parameters=VPAParameters.load(),
            code_version=CODE_VERSION,
        ).analyze(loaded, context)
    except (InputUnavailable, CalendarUnavailable, ChanVpaBarsError) as exc:
        print(json.dumps({"status": "unavailable", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    finally:
        client.close()

    payload = analysis_payload(analysis)
    if args.insight:
        payload["insight"] = build_insight(analysis, latest_complete_date=latest_complete)
    if args.signals_only:
        print(json.dumps(payload["signals"], ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
