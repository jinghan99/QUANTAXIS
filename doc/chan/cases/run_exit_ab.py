"""出场开关 A/B（连续净值，成对比较）。

对比四组：基线 / `C-8.14` 失效离场 / 结构回落进中枢 / 两者同开。
只读：不写数据库，只落 ``doc/chan/cases/exit_ab_YYYYMMDD.{json,md}``。
"""
from __future__ import annotations

import json
import pathlib
import sys
import types
from collections import Counter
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
from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader  # noqa: E402
from QUANTAXIS.QAStrategy.chan.portfolio import (  # noqa: E402
    PortfolioConfig,
    run_portfolio,
)
from QUANTAXIS.QAStrategy.chan.profiles import (  # noqa: E402
    trading_params,
    tuned_portfolio,
)

SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
START = "2020-01-02"


def variant(base: PortfolioConfig, **kwargs) -> PortfolioConfig:
    return PortfolioConfig(**{**base.__dict__, **kwargs})


def b2_zone_coverage(results) -> dict:
    """B2 是否能通过 ``b1_uid`` 回溯到中枢。"""
    counter = Counter()
    for res in results.values():
        by_uid = {s.uid: s for s in res.signals}
        zone_ids = {z.uid for z in res.zs_list}
        for signal in res.signals:
            if signal.type != "B2":
                continue
            counter["total"] += 1
            evidence = signal.evidence or {}
            zs_uid = evidence.get("zs_uid")
            if not zs_uid and evidence.get("b1_uid"):
                parent = by_uid.get(str(evidence["b1_uid"]))
                zs_uid = (getattr(parent, "evidence", {}) or {}).get("zs_uid")
            counter["with_zone" if zs_uid in zone_ids else "no_zone"] += 1
    return dict(counter)


def main() -> dict:
    loader = DailyBarLoader()
    end = loader.latest_complete_trade_date()
    results = {}
    for code in SYMBOLS:
        market = "SH" if code[0] in "56" else "SZ"
        bars = loader.load(code, START, end)
        if len(bars) < 250:
            continue
        for i, bar in enumerate(bars):
            bar.idx = i
        results[f"{market}{code}"] = analyze(bars, trading_params())
    loader.close()

    base = tuned_portfolio()
    variants = {
        "baseline": base,
        "invalidation": variant(base, use_invalidation=True),
        "zs_retrace": variant(base, exit_on_zs_retrace=True),
        "both": variant(base, use_invalidation=True, exit_on_zs_retrace=True),
    }
    runs = {}
    for name, cfg in variants.items():
        pf = run_portfolio(results, cfg)
        payload = pf.to_dict()
        runs[name] = {
            key: payload[key]
            for key in (
                "total_return", "max_drawdown", "calmar", "round_trips",
                "win_rate", "profit_factor", "exit_reason_counts",
            )
        }
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "scope": {"start": START, "end": end, "symbols": len(results)},
        "runs": runs,
        "b2_zone_coverage": b2_zone_coverage(results),
    }


def to_markdown(rep: dict) -> str:
    lines = [
        "# 出场开关 A/B（连续净值）",
        "",
        f"- 生成：{rep['generated']}",
        f"- 区间：{rep['scope']['start']} ~ {rep['scope']['end']}，{rep['scope']['symbols']} 只",
        f"- B2 中枢映射：{rep['b2_zone_coverage']}",
        "",
        "| 配置 | 收益 | 最大回撤 | Calmar | 回合 | 胜率 | 盈亏比 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, item in rep["runs"].items():
        lines.append(
            f"| {name} | {item['total_return']:+.2%} | {item['max_drawdown']:.2%} | "
            f"{item['calmar']} | {item['round_trips']} | {item['win_rate']:.2%} | "
            f"{item['profit_factor']} |"
        )
    lines += ["", "## 退出原因", "", "| 配置 | 分布 |", "| --- | --- |"]
    for name, item in rep["runs"].items():
        dist = ", ".join(f"{k}={v}" for k, v in item["exit_reason_counts"].items())
        lines.append(f"| {name} | {dist} |")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = main()
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"exit_ab_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(rep)
    (out / f"exit_ab_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
