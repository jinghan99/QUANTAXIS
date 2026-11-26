"""Phase 0 只读验收：10 只证券的“输入→结构”就绪检查。

只读：不写 MongoDB、不写研究集合、不下单。输出 JSON 供人工核对。

默认窗口：终点 = 最新**采集完整**交易日，起点 = 终点往前
``parameters_v1.json`` 的 ``analysis_window_days``（当前 730 自然日，约 485 根）。
可用 ``--window-days`` / ``--start`` / ``--end`` 覆盖。

用法：
    /home/jinghan/.venvs/quantaxis/bin/python doc/chanvpa/cases/preflight_series.py
    /home/jinghan/.venvs/quantaxis/bin/python doc/chanvpa/cases/preflight_series.py \
        --window-days 1095 --securities SH:600000,SZ:000001

任一只证券失败不会中断其余；退出码仅在“无任何可用证券”时为 1。
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[3]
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

from QUANTAXIS.QAData.chanvpa.bars import (  # noqa: E402
    ChanVpaBarsError,
    assert_series_match,
    frame_fingerprint,
    to_raw_bars,
)
from QUANTAXIS.QAData.vpa.contracts import InputUnavailable  # noqa: E402
from QUANTAXIS.QAData.vpa.validation import prepare_bars  # noqa: E402
from QUANTAXIS.QAFetch.chanvpa.inputs import ChanVpaInputSource  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAFetch.trading_calendar import CalendarUnavailable  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.contracts import make_context  # noqa: E402
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters  # noqa: E402

CODE_VERSION = "chanvpa-phase0-preflight"
DEFAULT_SECURITIES = (
    "SH:600000",
    "SZ:000001",
    "SH:601899",
    "SZ:300750",
    "SH:688981",
    "SZ:002594",
    "SH:600519",
    "SZ:000858",
    "SH:601318",
    "SZ:300059",
)
CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"


def _database():
    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    return client, client[config.get("database", "quantaxis")]


def inspect(source, security_id: str, start: str, end: str, parameters) -> dict:
    try:
        loaded = source.load(security_id, start, end)
        context = make_context(loaded, code_version=CODE_VERSION)
        frame = prepare_bars(context, loaded.stock, parameters)
        bars = to_raw_bars(frame, security_id=security_id)
        assert_series_match(frame, bars)
        result = ChanEngine(ChanParams()).analyze(
            bars, symbol=security_id.replace(":", ""), freq="D"
        )
    except CalendarUnavailable as exc:
        return {"security_id": security_id, "status": "unsupported", "reason": str(exc)}
    except InputUnavailable as exc:
        return {"security_id": security_id, "status": "unavailable", "reason": str(exc)}
    except ChanVpaBarsError as exc:
        return {"security_id": security_id, "status": "unavailable", "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 - 逐只隔离，保留类型与原文
        return {
            "security_id": security_id,
            "status": "failed",
            "reason": f"{type(exc).__name__}: {exc}",
        }

    confirmed = [signal for signal in result.signals if signal.dt_confirm is not None]
    return {
        "security_id": security_id,
        "name": loaded.name,
        "status": "completed",
        "bars": len(bars),
        "first_date": bars[0].dt.date().isoformat(),
        "last_date": bars[-1].dt.date().isoformat(),
        "snapshot_kind": loaded.meta.get("snapshot_kind"),
        "snapshot_id": loaded.meta.get("snapshot_id"),
        "coverage": loaded.meta.get("coverage"),
        "price_basis": "qfq",
        "volume_unit": "shares",
        "fingerprint": frame_fingerprint(frame)[:16],
        "zs_count": len(result.zs_list),
        "bi_count": len(result.bis),
        "signals": len(result.signals),
        "confirmed_signals": len(confirmed),
        "confirmed_types": sorted({signal.type for signal in confirmed}),
        "params_hash": result.params_hash,
    }


def latest_complete_day(database) -> str:
    """最后一条采集完整的交易日（复用缠论 loader 的完整性判定）。"""
    loader = DailyBarLoader(collection=database.stock_day)
    return loader.latest_complete_trade_date()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--window-days",
        type=int,
        default=None,
        help="回看自然日；默认取 parameters_v1.json 的 analysis_window_days",
    )
    parser.add_argument("--start", default=None, help="显式起点（覆盖 --window-days）")
    parser.add_argument("--end", default=None, help="终点；默认最新完整交易日")
    parser.add_argument("--securities", default=",".join(DEFAULT_SECURITIES))
    args = parser.parse_args()

    client, database = _database()
    vpa_parameters = VPAParameters.load()
    chanvpa_parameters = ChanVpaParams.load()
    if args.window_days is not None:
        chanvpa_parameters = chanvpa_parameters.replace(analysis_window_days=args.window_days)
        chanvpa_parameters.validate()

    end = args.end or latest_complete_day(database)
    start = args.start or (
        date.fromisoformat(end) - timedelta(days=chanvpa_parameters.analysis_window_days)
    ).isoformat()

    rows = []
    try:
        source = ChanVpaInputSource(database)
        for security_id in [item.strip() for item in args.securities.split(",") if item.strip()]:
            rows.append(inspect(source, security_id, start, end, vpa_parameters))
    finally:
        client.close()

    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    payload = {
        "window": [start, end],
        "analysis_window_days": chanvpa_parameters.analysis_window_days,
        "chanvpa_parameter_version": chanvpa_parameters.version,
        "chanvpa_parameter_hash": chanvpa_parameters.params_hash(),
        "code_version": CODE_VERSION,
        "vpa_parameter_version": vpa_parameters.version,
        "counts": counts,
        "rows": rows,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if counts.get("completed", 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
