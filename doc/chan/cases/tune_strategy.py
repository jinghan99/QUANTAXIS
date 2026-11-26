"""策略参数小网格对比（样本内选参，样本外复验）。

只读真实行情；输出各变体的样本内/样本外收益、回撤、交易数与暴露度。

用法::

    python doc/chan/cases/tune_strategy.py
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys
import types
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules[_name] = _pkg

from QUANTAXIS.QAIndicator.chan.engine import analyze  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, run_backtest  # noqa: E402

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START, END = "2021-01-01", "2026-11-09"
IS_END, OOS_START = "2023-12-31", "2024-01-01"

VARIANTS = {
    "baseline_signal": dict(stop_mode="signal"),
    "no_stop": dict(stop_mode="none"),
    "buffer_3pct": dict(stop_mode="buffer", stop_buffer=0.03),
    "buffer_5pct": dict(stop_mode="buffer", stop_buffer=0.05),
    "trail_8pct": dict(stop_mode="trailing", trail_pct=0.08),
    "trail_12pct": dict(stop_mode="trailing", trail_pct=0.12),
    "no_stop_b12": dict(stop_mode="none", buy_types=("B1", "B2")),
    "no_stop_b1": dict(stop_mode="none", buy_types=("B1",)),
    "buffer5_b12": dict(stop_mode="buffer", stop_buffer=0.05, buy_types=("B1", "B2")),
    "no_stop_hold": dict(stop_mode="none", exit_on_signal=False),
}


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def run_variant(results, cfg, bars_by_code):
    rets, dds, trades, exps = [], [], [], []
    for code, res in results.items():
        bt = run_backtest(res, cfg, bars_by_code[code])
        rets.append(bt.metrics.total_return)
        dds.append(bt.metrics.max_drawdown)
        trades.append(len(bt.trades) // 2)
        exps.append(bt.metrics.exposure_ratio)
    return {
        "mean_return": round(statistics.mean(rets), 6),
        "median_return": round(statistics.median(rets), 6),
        "mean_mdd": round(statistics.mean(dds), 6),
        "trades": sum(trades),
        "exposure": round(statistics.mean(exps), 6),
    }


def main() -> None:
    loader = DailyBarLoader()
    try:
        raw = loader.load_many(SYMBOLS, START, END)
    finally:
        loader.close()

    windows = {
        "in_sample": (START, IS_END),
        "out_of_sample": (OOS_START, END),
    }
    prepared = {}
    for name, (s, e) in windows.items():
        prepared[name] = {}
        for code, bars in raw.items():
            w = window(bars, s, e)
            if len(w) < 120:
                continue
            for i, b in enumerate(w):
                b.idx = i
            prepared[name][code] = (analyze(w), w)

    bh = {
        name: round(
            statistics.mean(v[1][-1].close / v[1][0].close - 1 for v in data.values()), 6
        )
        for name, data in prepared.items()
    }

    out = {"buy_hold": bh, "variants": {}}
    for vname, kwargs in VARIANTS.items():
        cfg = StrategyConfig(**kwargs)
        row = {}
        for name, data in prepared.items():
            results = {code: res for code, (res, _w) in data.items()}
            bars_map = {code: w for code, (_res, w) in data.items()}
            row[name] = run_variant(results, cfg, bars_map)
        out["variants"][vname] = row

    p = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (p / f"tune_{stamp}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"buy_hold: {bh}")
    print(f"{'variant':16s} {'IS_ret':>8s} {'IS_mdd':>7s} {'IS_exp':>7s} "
          f"{'OOS_ret':>8s} {'OOS_mdd':>7s} {'OOS_exp':>7s} {'trades':>6s}")
    for vname, row in out["variants"].items():
        i, o = row["in_sample"], row["out_of_sample"]
        print(f"{vname:16s} {i['mean_return']:8.4f} {i['mean_mdd']:7.4f} {i['exposure']:7.3f} "
              f"{o['mean_return']:8.4f} {o['mean_mdd']:7.4f} {o['exposure']:7.3f} "
              f"{i['trades'] + o['trades']:6d}")


if __name__ == "__main__":
    main()
