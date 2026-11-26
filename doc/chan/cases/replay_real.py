"""真实行情结构重放（只读）：T1 前缀不重画 + T2 起点无关。

对给定证券，用 canonical QFQ 日线验证：
- T1：对若干截断日 ``t``，只用 <=t 的数据重算；“已锁定”的笔（``edt<=t``）
  与已关闭中枢必须出现在全量结果中；
- T2：窗口起点后移 16/32/64 根后，最近 150 根内（按 ``sdt``）的中枢集合
  与全量结果一致。

不写库、不发网络请求。输出 JSON 摘要到 stdout；有差异时返回 1。

用法：
    python doc/chan/cases/replay_real.py \
        --securities SH:600519,SH:601318 --start 2024-01-01 --end 2026-11-23
"""
from __future__ import annotations

import argparse
from datetime import datetime, time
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
        module = types.ModuleType(_name)
        module.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = module

from QUANTAXIS.QAIndicator.chan.bars import RawBar  # noqa: E402
from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402

CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"
DEFAULT = ("SH:600000,SH:600036,SH:600519,SH:600030,SH:600276,SH:600887,"
           "SH:601318,SH:601398,SH:601857,SH:601899,SH:601166,SH:601288,"
           "SH:601088,SH:600028,SH:600048,SH:600585,SH:601668,SH:601628,"
           "SH:601601,SH:600690")


def _key_bi(bar) -> tuple:
    return (bar.sdt, bar.edt, bar.direction,
            round(bar.start_price, 4), round(bar.end_price, 4))


def _key_zs(zone) -> tuple:
    return (zone.sdt, zone.edt, round(zone.zg, 4), round(zone.zd, 4))


def _bars(code: str, rows: list, market: str = "SH") -> list:
    rows = sorted(rows, key=lambda row: row["date"])
    return [RawBar(
        symbol=f"{market}{code}",
        dt=datetime.combine(datetime.fromisoformat(str(row["date"])).date(), time.min),
        open=float(row["open"]), high=float(row["high"]),
        low=float(row["low"]), close=float(row["close"]),
        vol=float(row.get("vol") or 0.0),
        amount=float(row.get("amount") or 0.0),
        freq="D", idx=index,
    ) for index, row in enumerate(rows)]


def _check(symbol: str, bars: list, params: ChanParams) -> dict:
    full = ChanEngine(params).analyze(bars, symbol=symbol.replace(":", ""), freq="D")
    full_bi = {_key_bi(bar) for bar in full.bis}
    full_zs = {_key_zs(zone) for zone in full.zs_list}

    t1_checked_bi = t1_checked_zs = 0
    t1_missing = []
    for offset in (160, 120, 80):
        cut = len(bars) - 1 - offset
        if cut < 150:
            continue
        prefix = ChanEngine(params).analyze(bars[:cut + 1], symbol=symbol.replace(":", ""), freq="D")
        # 最后一笔仍可能延伸（尚未被下一笔锁定），不属于“已锁定”。
        for bar in prefix.bis[:-1]:
            if bar.edt <= bars[cut].dt:
                t1_checked_bi += 1
                if _key_bi(bar) not in full_bi:
                    t1_missing.append({"kind": "bi", "cut": bars[cut].dt.date().isoformat(),
                                       "key": [str(item) for item in _key_bi(bar)]})
        for zone in prefix.zs_list:
            if not zone.is_open:
                t1_checked_zs += 1
                if _key_zs(zone) not in full_zs:
                    t1_missing.append({"kind": "zs", "cut": bars[cut].dt.date().isoformat(),
                                       "key": [str(item) for item in _key_zs(zone)]})

    cutoff = bars[-150].dt
    base_zs = {_key_zs(zone) for zone in full.zs_list if zone.sdt >= cutoff}
    t2_missing = []
    for drop in (16, 32, 64):
        shifted = ChanEngine(params).analyze(bars[drop:], symbol=symbol.replace(":", ""), freq="D")
        current = {_key_zs(zone) for zone in shifted.zs_list if zone.sdt >= cutoff}
        if current != base_zs:
            t2_missing.append({"drop": drop, "missing": len(base_zs - current),
                               "extra": len(current - base_zs)})

    return {
        "symbol": symbol,
        "bars": len(bars),
        "t1_checked_bi": t1_checked_bi,
        "t1_checked_zs": t1_checked_zs,
        "t1_mismatches": t1_missing[:5],
        "t1_mismatch_total": len(t1_missing),
        "t2_base_zs": len(base_zs),
        "t2_mismatches": t2_missing,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--securities", default=DEFAULT)
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2026-11-23")
    args = parser.parse_args()

    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    database = client[config.get("database", "quantaxis")]
    pairs = [item.strip() for item in args.securities.split(",") if item.strip()]
    by_market: dict[str, dict[str, list]] = {}
    for security in pairs:
        market, code = security.split(":")
        by_market.setdefault(market, {}).setdefault(code, [])
    try:
        snapshot = database.stock_day_qfq_canonical.find_one(
            {"environment": "dev", "status": "completed"}, {"_id": 0, "snapshot_id": 1})
        if not snapshot:
            raise SystemExit("缺少 canonical QFQ 快照")
        results = []
        for market, codes in by_market.items():
            docs = database.stock_day_qfq.find(
                {"snapshot_id": snapshot["snapshot_id"], "market": market,
                 "code": {"$in": list(codes)},
                 "date": {"$gte": args.start, "$lte": args.end}},
                {"_id": 0, "code": 1, "date": 1, "open": 1, "high": 1,
                 "low": 1, "close": 1, "vol": 1, "amount": 1},
            ).batch_size(5000)
            grouped: dict[str, list] = {}
            for doc in docs:
                grouped.setdefault(str(doc["code"]), []).append(doc)
            for code in codes:
                rows = grouped.get(code) or []
                if len(rows) < 300:
                    results.append({"symbol": f"{market}:{code}", "bars": len(rows),
                                    "skipped": "少于 300 根"})
                    continue
                try:
                    results.append(_check(f"{market}:{code}", _bars(code, rows, market),
                                          ChanParams(zs_basis="bi")))
                except Exception as exc:  # noqa: BLE001 - 单只失败不掩盖
                    results.append({"symbol": f"{market}:{code}",
                                    "error": f"{type(exc).__name__}: {exc}"})
    finally:
        client.close()

    summary = {
        "window": [args.start, args.end],
        "tested": len([item for item in results if "t1_mismatch_total" in item]),
        "t1_checked_bi": sum(item.get("t1_checked_bi", 0) for item in results),
        "t1_checked_zs": sum(item.get("t1_checked_zs", 0) for item in results),
        "t1_mismatch_total": sum(item.get("t1_mismatch_total", 0) for item in results),
        "t2_mismatch_symbols": sum(1 for item in results if item.get("t2_mismatches")),
        "results": results,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["t1_mismatch_total"] == 0 and summary["t2_mismatch_symbols"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
