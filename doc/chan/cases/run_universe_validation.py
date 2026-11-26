"""大股票池验证：检验策略优势是否来自 30 只标的的选择偏差。

宇宙构造（可复现）：
1. 取 2021-01-04 当天有交易的 A 股（60/00/30/68 开头，排除北交所与 B 股）；
2. 按 (market, code) 排序后等距抽样 N 只（默认 240）；
3. 要求 2021-01-01 ~ 2026-11-09 至少有 1200 根日线。

对照：
- `tuned_v1`：bi 中枢 + trailing 8%
- `baseline_signal`：bi 中枢 + 信号价止损

只读数据库；输出 ``universe_YYYYMMDD.json/.md``。
"""
from __future__ import annotations

import json
import os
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

from QUANTAXIS.QAIndicator.chan.engine import ChanEngine  # noqa: E402
from QUANTAXIS.QAIndicator.chan.signals import confirm_by_breakout  # noqa: E402
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.backtest import StrategyConfig, run_backtest  # noqa: E402

START, END = "2021-01-01", "2026-11-09"
IS_END, OOS_START = "2023-12-31", "2024-01-01"
N = int(os.environ.get("UNIVERSE_N", "240"))
SNAPSHOT_DATE = "2021-01-04"


def select_universe(n: int) -> list[str]:
    loader = DailyBarLoader()
    try:
        docs = list(
            loader.collection.database["stock_list"].find(
                {}, {"_id": 0, "code": 1, "market": 1, "name": 1}
            )
        )
    finally:
        loader.close()

    # 说明：stock_list 为“当前在市”列表，存在幸存者偏差；ST/退市名一律排除。
    codes = sorted(
        {
            f"{d['market']}{d['code']}"
            for d in docs
            if d["code"][:2] in ("60", "00", "30", "68")
            and "ST" not in (d.get("name") or "").upper()
            and "退" not in (d.get("name") or "")
        }
    )
    if not codes:
        raise RuntimeError("无法构造股票池")
    step = max(1, len(codes) // n)
    return codes[::step][:n]


def window(bars, start, end):
    return [b for b in bars if start <= b.dt.strftime("%Y-%m-%d") <= end]


def stats(values: list[float]) -> dict:
    if not values:
        return {}
    s = sorted(values)
    q = lambda p: s[min(len(s) - 1, int(p * len(s)))]
    return {
        "mean": round(statistics.mean(s), 6),
        "median": round(statistics.median(s), 6),
        "p25": round(q(0.25), 6),
        "p75": round(q(0.75), 6),
        "positive_ratio": round(sum(1 for v in s if v > 0) / len(s), 4),
    }


def main() -> None:
    symbols = select_universe(N)
    loader = DailyBarLoader()
    raw = {}
    failed = []
    for sym in symbols:
        code = sym[-6:]
        try:
            bars = loader.load(code, START, END)
        except Exception as exc:  # noqa: BLE001 - 记录原因，不伪造数据
            failed.append({"symbol": sym, "reason": str(exc)[:80]})
            continue
        if len(bars) < 1200:
            failed.append({"symbol": sym, "reason": f"bars={len(bars)} < 1200"})
            continue
        raw[sym] = bars
    loader.close()

    eng = ChanEngine(ChanParams(zs_basis="bi"))
    windows = {"in_sample": (START, IS_END), "out_of_sample": (OOS_START, END)}
    prepared = {}
    for name, (s, e) in windows.items():
        prepared[name] = {}
        for sym, bars in raw.items():
            w = window(bars, s, e)
            if len(w) < 120:
                continue
            for i, b in enumerate(w):
                b.idx = i
            res = eng.analyze(w)
            if os.environ.get("CONFIRM") == "breakout":
                confirm_by_breakout(res.signals, w)
            prepared[name][sym] = (res, w)

    configs = {
        "tuned_v1": StrategyConfig(stop_mode="trailing", trail_pct=0.08),
        "baseline_signal": StrategyConfig(stop_mode="signal"),
    }

    report: dict = {
        "generated": date.today().isoformat(),
        "universe": {
            "snapshot": SNAPSHOT_DATE,
            "requested": N,
            "loaded": len(raw),
            "failed": len(failed),
            "sample_failures": failed[:5],
        },
        "data": {
            "source": "quantaxis.stock_day",
            "adj": "raw",
            "zs_basis": "bi",
            "confirm": eng.params.confirm_mode,
        },
        "windows": {},
    }

    for name, data in prepared.items():
        bh = [w[-1].close / w[0].close - 1 for _r, w in data.values()]
        bh_mdd = []
        for _r, w in data.values():
            peak, mdd = w[0].close, 0.0
            for b in w:
                peak = max(peak, b.close)
                mdd = max(mdd, (peak - b.close) / peak)
            bh_mdd.append(mdd)
        block = {
            "symbols": len(data),
            "buy_hold": stats(bh),
            "buy_hold_mdd_mean": round(statistics.mean(bh_mdd), 6),
            "configs": {},
        }
        for cname, cfg in configs.items():
            rets, dds, exps, trades, sigs = [], [], [], 0, 0
            for sym, (res, w) in data.items():
                bt = run_backtest(res, cfg, w)
                rets.append(bt.metrics.total_return)
                dds.append(bt.metrics.max_drawdown)
                exps.append(bt.metrics.exposure_ratio)
                trades += len(bt.trades) // 2
                sigs += len(res.signals)
            beat = sum(1 for r, b in zip(rets, bh) if r > b) / len(rets)
            block["configs"][cname] = {
                "returns": stats(rets),
                "mdd_mean": round(statistics.mean(dds), 6),
                "exposure_mean": round(statistics.mean(exps), 6),
                "calmar": round(
                    statistics.mean(rets) / max(statistics.mean(dds), 1e-9), 3
                ),
                "trades": trades,
                "signals": sigs,
                "beat_buy_hold_ratio": round(beat, 4),
            }
        report["windows"][name] = block

    out_dir = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out_dir / f"universe_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / f"universe_{stamp}.md").write_text(_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _md(rep: dict) -> str:
    lines = [
        "# 大股票池验证",
        "",
        f"- 生成：{rep['generated']}",
        f"- 股票池：`stock_list`（当前在市，含幸存者偏差），请求 "
        f"{rep['universe']['requested']}，成功 {rep['universe']['loaded']}，"
        f"失败 {rep['universe']['failed']}",
        f"- 数据：{rep['data']['source']}（{rep['data']['adj']}），"
        f"中枢口径 {rep['data']['zs_basis']}",
        "",
        "| 窗口 | 标的 | 配置 | 平均 | 中位 | P25 | P75 | 胜率 | 回撤 | 暴露 | Calmar | 跑赢买入持有 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for wname, block in rep["windows"].items():
        for cname, c in block["configs"].items():
            r = c["returns"]
            lines.append(
                f"| {wname} | {block['symbols']} | {cname} | {r['mean']} | {r['median']} | "
                f"{r['p25']} | {r['p75']} | {r['positive_ratio']} | {c['mdd_mean']} | "
                f"{c['exposure_mean']} | {c['calmar']} | {c['beat_buy_hold_ratio']} |"
            )
        bh = block["buy_hold"]
        lines.append(
            f"| {wname} | {block['symbols']} | buy_hold | {bh['mean']} | {bh['median']} | "
            f"{bh['p25']} | {bh['p75']} | {bh['positive_ratio']} | "
            f"{block['buy_hold_mdd_mean']} | 1.0 | - | - |"
        )
    lines += ["", "> 收益为单标的、全仓、含费用/滑点/T+1 的等权统计，不代表组合表现。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
