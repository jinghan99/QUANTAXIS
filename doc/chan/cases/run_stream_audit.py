"""Wave 2：最终信号 vs 流式信号簿的对照（只读）。

用法：``python doc/chan/cases/run_stream_audit.py``
输出：``doc/chan/cases/stream_audit_YYYYMMDD.{json,md}``
"""
from __future__ import annotations

import dataclasses
import json
import pathlib
import sys
import types
from datetime import date, datetime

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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, market_of  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import run_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_portfolio  # noqa: E402
from QUANTAXIS.QAStrategy.chan.stream import collect_streaming_signals  # noqa: E402

SYMBOLS = ["600000", "600036", "000001", "000002", "300750"]
START = "2021-01-01"
END = "2026-11-14"


def analyze_fn(bars, params):
    return analyze(list(bars), params)


def summarize(pf) -> dict:
    d = pf.to_dict()
    return {k: d[k] for k in
            ("total_return", "max_drawdown", "calmar", "round_trips", "win_rate")}


def main() -> dict:
    loader = DailyBarLoader()
    params = trading_params()
    cfg = tuned_portfolio()
    final_results = {}
    stream_results = {}
    detail = []
    for code in SYMBOLS:
        bars = loader.load(code, START, END, market=market_of(code))
        for i, bar in enumerate(bars):
            bar.idx = i
        final = analyze(bars, params)
        book = collect_streaming_signals(bars, params, analyze_fn, step=5)
        streamed = dataclasses.replace(final, signals=book.to_list())
        key = final.symbol
        final_results[key] = final
        stream_results[key] = streamed
        detail.append({
            "symbol": key,
            "final_signals": len(final.signals),
            "stream_signals": len(book.signals),
            "superseded": len(book.superseded),
        })
    loader.close()

    final_pf = run_portfolio(final_results, cfg)
    stream_pf = run_portfolio(stream_results, cfg)
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"symbols": len(final_results), "start": START, "end": END,
                  "config": "tuned_portfolio()"},
        "final": {"metrics": summarize(final_pf),
                  "exit_reasons": final_pf.to_dict()["exit_reason_counts"]},
        "stream": {"metrics": summarize(stream_pf),
                   "exit_reasons": stream_pf.to_dict()["exit_reason_counts"]},
        "per_symbol": detail,
    }


def to_markdown(rep: dict) -> str:
    f, s = rep["final"]["metrics"], rep["stream"]["metrics"]
    lines = [
        "# Wave 2 · 最终信号 vs 流式信号簿",
        "",
        f"- 生成：{rep['generated']}",
        f"- 范围：{rep['scope']['symbols']} 只，{rep['scope']['start']} ~ {rep['scope']['end']}",
        "",
        "| 指标 | 最终结构（现状） | 流式簿（保留曾确认） |",
        "| --- | ---: | ---: |",
        f"| 总收益 | {f['total_return']:+.2%} | {s['total_return']:+.2%} |",
        f"| 最大回撤 | {f['max_drawdown']:.2%} | {s['max_drawdown']:.2%} |",
        f"| Calmar | {f['calmar']} | {s['calmar']} |",
        f"| 回合 | {f['round_trips']} | {s['round_trips']} |",
        f"| 胜率 | {f['win_rate']:.2%} | {s['win_rate']:.2%} |",
        "",
        "| 标的 | 最终信号 | 流式信号 | 被改写 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for item in rep["per_symbol"]:
        lines.append(
            f"| {item['symbol']} | {item['final_signals']} | "
            f"{item['stream_signals']} | {item['superseded']} |"
        )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"stream_audit_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"stream_audit_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
