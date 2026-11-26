"""三评分样本内验证（只读）：历史 B2 信号的三评分 vs 未来收益。

默认批量扫描沪市 A 股（canonical QFQ），也可指定证券。

只做研究：不写 MongoDB、不下单。输出 JSON 到 stdout。
这是**样本内**描述（每个信号按确认日重算结构），不是样本外验证；
样本不足时 IC/分位输出 null，不补 0。
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
import json
import pathlib
import re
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

from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAIndicator.chan.bars import RawBar  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAIndicator.chanvpa.score_system import build_score_system  # noqa: E402
from QUANTAXIS.QAIndicator.chanvpa.score_system_params import ScoreSystemParams  # noqa: E402
from QUANTAXIS.QAIndicator.vpa.features import calculate_features  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.validation import summarize  # noqa: E402
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters  # noqa: E402

CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"
A_SHARE = re.compile(r"^(600|601|603|605|688|689)")


def _database():
    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    return client, client[config.get("database", "quantaxis")]


def _features(bars):
    import pandas as pd

    frame = pd.DataFrame.from_records([{
        "date": bar.dt.date(), "security_id": bar.symbol,
        "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
        "volume": bar.vol, "amount": bar.amount,
    } for bar in bars])
    return calculate_features(frame, VPAParameters.load())


def _records_for(security_id, bars, params, horizon, signal_types=("B2",)):
    features = None
    full = ChanEngine(ChanParams()).analyze(bars, symbol=security_id.replace(":", ""), freq="D")
    index = {bar.dt.date(): i for i, bar in enumerate(bars)}
    records = []
    for signal in full.signals:
        if signal.type not in signal_types or signal.direction <= 0 or signal.dt_confirm is None:
            continue
        confirmed = signal.dt_confirm.date()
        position = index.get(confirmed)
        if position is None or position + horizon >= len(bars):
            continue
        prefix_bars = bars[:position + 1]
        if features is None:
            features = _features(bars)
        prefix_features = features.iloc[:position + 1]
        prefix_chan = ChanEngine(ChanParams()).analyze(
            prefix_bars, symbol=security_id.replace(":", ""), freq="D")
        score = build_score_system(prefix_chan, prefix_features, prefix_bars, (), confirmed, params)
        modules = score.get("modules") or {}
        vpa_module = modules.get("vpa") or {}
        base = float(bars[position].close)
        records.append({
            "security_id": security_id,
            "signal_type": signal.type,
            "confirmed_on": confirmed.isoformat(),
            "composite": score.get("composite"),
            "chan": (modules.get("chan") or {}).get("score"),
            "supply": (vpa_module.get("supply") or {}).get("score"),
            "demand": (vpa_module.get("demand") or {}).get("score"),
            "trend": (modules.get("trend") or {}).get("score"),
            "return": float(bars[position + horizon].close) / base - 1 if base > 0 else None,
        })
    return records


def _scan_sh(database, as_of, start, limit, params, horizon, signal_types=("B2",)):
    snapshot = database.stock_day_qfq_canonical.find_one(
        {"environment": "dev", "status": "completed"}, {"_id": 0, "snapshot_id": 1})
    if not snapshot:
        raise RuntimeError("缺少 canonical QFQ 快照")
    rows = list(database.stock_list.find({"market": "SH"}, {"_id": 0, "code": 1, "name": 1}))
    codes = [str(row["code"]) for row in rows
             if A_SHARE.match(str(row["code"])) and "ST" not in (row.get("name") or "").upper()]
    codes = sorted(codes)[:limit] if limit else sorted(codes)
    records = []
    coverage = {"universe": len(codes), "scanned": 0, "with_signals": 0, "failed": 0}
    for offset in range(0, len(codes), 400):
        chunk = codes[offset:offset + 400]
        docs = list(database.stock_day_qfq.find(
            {"snapshot_id": snapshot["snapshot_id"], "market": "SH", "code": {"$in": chunk},
             "date": {"$gte": start, "$lte": as_of}},
            {"_id": 0, "code": 1, "date": 1, "open": 1, "high": 1, "low": 1,
             "close": 1, "vol": 1, "amount": 1},
        ).batch_size(5000))
        grouped = {}
        for doc in docs:
            grouped.setdefault(str(doc["code"]), []).append(doc)
        for code, items in grouped.items():
            if len(items) < 250:
                continue
            items.sort(key=lambda item: item["date"])
            bars = [RawBar(
                symbol=f"SH{code}",
                dt=datetime.combine(date.fromisoformat(item["date"]), time.min),
                open=float(item["open"]), high=float(item["high"]),
                low=float(item["low"]), close=float(item["close"]),
                vol=float(item.get("vol") or 0), amount=float(item.get("amount") or 0),
                freq="D", idx=index,
            ) for index, item in enumerate(items)]
            coverage["scanned"] += 1
            try:
                found = _records_for(f"SH:{code}", bars, params, horizon, signal_types)
            except Exception:  # noqa: BLE001
                coverage["failed"] += 1
                continue
            if found:
                coverage["with_signals"] += 1
                records.extend(found)
    return records, coverage


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", default="sh", choices=("sh", "securities"))
    parser.add_argument("--securities", default="SH:600760,SH:601008,SH:600031,SH:601318")
    parser.add_argument("--limit", type=int, default=400)
    parser.add_argument("--horizon", type=int, default=5, choices=(1, 3, 5, 10, 20))
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--signal-from", default=None)
    parser.add_argument("--signal-to", default=None)
    parser.add_argument("--types", default="B1,B2,B3",
                        help="逗号分隔的买点类型，如 B2 或 B1,B2,B3")
    args = parser.parse_args()
    signal_types = tuple(item.strip().upper() for item in args.types.split(",")
                         if item.strip())

    client, database = _database()
    params = ScoreSystemParams.load()
    try:
        loader = DailyBarLoader(collection=database.stock_day)
        as_of = args.end or loader.latest_complete_trade_date()
        start = args.start or (date.fromisoformat(as_of) - timedelta(days=730)).isoformat()
        if args.scope == "sh":
            records, coverage = _scan_sh(database, as_of, start, args.limit, params,
                                         args.horizon, signal_types)
        else:
            from QUANTAXIS.QAData.chanvpa.bars import to_raw_bars
            from QUANTAXIS.QAData.vpa.validation import prepare_bars
            from QUANTAXIS.QAFetch.chanvpa.inputs import ChanVpaInputSource
            from QUANTAXIS.QAStrategy.chanvpa.contracts import make_context

            records, coverage = [], {}
            source = ChanVpaInputSource(database)
            for security_id in [item.strip() for item in args.securities.split(",") if item.strip()]:
                loaded = source.load(security_id, start, as_of)
                context = make_context(loaded, code_version="score-validation")
                frame = prepare_bars(context, loaded.stock, VPAParameters.load())
                bars = to_raw_bars(frame, security_id=security_id)
                found = _records_for(security_id, bars, params, args.horizon, signal_types)
                coverage[security_id] = len(found)
                records.extend(found)
    finally:
        client.close()

    if args.signal_from:
        records = [row for row in records if row["confirmed_on"] >= args.signal_from]
    if args.signal_to:
        records = [row for row in records if row["confirmed_on"] <= args.signal_to]

    by_type = {
        sig_type: summarize([row for row in records if row["signal_type"] == sig_type])
        for sig_type in signal_types
    }
    payload = {
        "horizon": args.horizon,
        "signal_types": list(signal_types),
        "signal_window": [args.signal_from, args.signal_to],
        "window": [start, as_of],
        "coverage": coverage,
        "params_hash": params.params_hash(),
        "summary": summarize(records),
        "by_type": by_type,
        "records": records,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if records else 1


if __name__ == "__main__":
    raise SystemExit(main())
