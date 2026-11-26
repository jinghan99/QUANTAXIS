"""VPA 事件研究（只读）：每类标记出现后 1/5/10/20 日收益 vs 全样本基准。

用法：
    python doc/chan/cases/vpa_event_study.py --security SH:601899
输出 JSON 到 stdout，不写库。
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
        module = types.ModuleType(_name)
        module.__path__ = [str(_ROOT / _rel)]  # type: ignore[attr-defined]
        sys.modules[_name] = module

from QUANTAXIS.QAData.chanvpa.bars import to_raw_bars  # noqa: E402
from QUANTAXIS.QAData.vpa.validation import prepare_bars  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAFetch.chanvpa.inputs import ChanVpaInputSource  # noqa: E402
from QUANTAXIS.QAIndicator.vpa.features import calculate_features  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.contracts import make_context  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.vpa_events import build_observations  # noqa: E402
from QUANTAXIS.QAStrategy.chanvpa.vpa_labels import VPA_LABELS  # noqa: E402
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters  # noqa: E402

CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"
HORIZONS = (1, 5, 10, 20)


def _stats(values):
    usable = [value for value in values if value is not None]
    if not usable:
        return {"sample": 0}
    return {
        "sample": len(usable),
        "mean_return": round(sum(usable) / len(usable), 6),
        "up_rate": round(sum(1 for value in usable if value > 0) / len(usable), 6),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--securities",
                        default="SH:601899,SH:600000,SH:601318")
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    args = parser.parse_args()

    from pymongo import MongoClient

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=5_000)
    database = client[config.get("database", "quantaxis")]
    parameters = VPAParameters.load()
    values = {horizon: {"baseline": [], "events": {kind: [] for kind in VPA_LABELS}}
              for horizon in HORIZONS}
    coverage = {}
    try:
        loader = DailyBarLoader(collection=database.stock_day)
        end = args.end or loader.latest_complete_trade_date()
        start = args.start or (date.fromisoformat(end) - timedelta(days=730)).isoformat()
        for security in [item.strip() for item in args.securities.split(",") if item.strip()]:
            try:
                loaded = ChanVpaInputSource(database).load(security, start, end)
                context = make_context(loaded, code_version="vpa-event-study")
                frame = prepare_bars(context, loaded.stock, parameters)
                bars = to_raw_bars(frame, security_id=security)
                features = calculate_features(frame, parameters)
                observations = build_observations(features, parameters)
            except Exception as exc:  # noqa: BLE001 - 单只失败不影响其余
                coverage[security] = f"failed: {type(exc).__name__}: {exc}"
                continue
            index = {bar.dt.date(): position for position, bar in enumerate(bars)}
            closes = [float(bar.close) for bar in bars]
            coverage[security] = {"bars": len(bars), "events": len(observations)}

            def forward(position, horizon):
                if position + horizon >= len(closes):
                    return None
                return closes[position + horizon] / closes[position] - 1

            for horizon in HORIZONS:
                values[horizon]["baseline"].extend(
                    forward(position, horizon) for position in range(len(bars)))
                for kind in VPA_LABELS:
                    positions = sorted({
                        index[item.observed_on] for item in observations
                        if item.kind == kind and item.status not in ("failed", "expired")
                        and item.observed_on in index
                    })
                    values[horizon]["events"][kind].extend(
                        forward(position, horizon) for position in positions)
    finally:
        client.close()

    result = {"securities": args.securities, "window": [start, end],
              "coverage": coverage, "horizons": {}}
    for horizon in HORIZONS:
        baseline = _stats(values[horizon]["baseline"])
        events = {}
        for kind, (label, tone) in VPA_LABELS.items():
            stats = _stats(values[horizon]["events"][kind])
            if stats["sample"]:
                stats["label"] = label
                stats["tone"] = tone
                stats["edge_vs_baseline"] = round(
                    stats["mean_return"] - baseline.get("mean_return", 0.0), 6)
                events[kind] = stats
        result["horizons"][str(horizon)] = {"baseline": baseline, "events": events}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
