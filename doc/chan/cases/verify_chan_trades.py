"""只读逐笔台账 + 回测对账报告。

读取 ``quantaxis.stock_day`` 原始日线，跑缠论结构 → 信号 → 单标的回测，
把每一笔买入/卖出配对成回合，核对净值、现金、已实现/未实现盈亏和绩效指标，
并输出可复核的 JSON / CSV / Markdown 证据。

只读：不写 MongoDB、不创建索引、不接交易网关。
写文件：默认写入 ``doc/chan/cases/chan_trades_<时间戳>.{json,csv,md}``。

用法::

    /home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/verify_chan_trades.py
    /home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/verify_chan_trades.py \
        --symbols 600000,000001 --start 2024-01-01 --end 2026-11-12
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import pathlib
import statistics
import sys
import types
from datetime import date, datetime
from typing import Any, Dict, List, Optional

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
from QUANTAXIS.QAIndicator.chan.params import ChanParams  # noqa: E402
from QUANTAXIS.QAFetch.chan.loader import (  # noqa: E402
    DailyBarLoader, DataUnavailable)
from QUANTAXIS.QAStrategy.chan.audit import (  # noqa: E402
    audit_backtest, normalize_symbol)
from QUANTAXIS.QAStrategy.chan.backtest import (  # noqa: E402
    StrategyConfig, run_backtest)

DEFAULT_SYMBOLS = [
    "600000", "600036", "600519", "601318", "600030", "600887",
    "601166", "601288", "600276", "600309", "600585", "601088",
    "000001", "000002", "000333", "000651", "000858", "002415",
    "002594", "002714", "300750", "300059", "300124", "300760",
    "601012", "601398", "601857", "601988", "603259", "688981",
]
MIN_BARS = 120
SIGNAL_TYPES = ("B1", "B2", "B3", "S1", "S2", "S3")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default="",
                        help="逗号分隔的 6 位代码，支持 SH:600000 形式；留空用默认 30 只")
    parser.add_argument("--limit", type=int, default=30,
                        help="未指定 --symbols 时取默认池前 N 只（默认 30）")
    parser.add_argument("--start", default="2021-01-01")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--basis", default="bi", choices=("bi", "xd"),
                        help="中枢基准（默认 bi）")
    parser.add_argument("--stop-mode", default="trailing",
                        choices=("trailing", "signal", "buffer", "none"))
    parser.add_argument("--trail", type=float, default=0.08)
    parser.add_argument("--stop-buffer", type=float, default=0.0)
    parser.add_argument("--output-dir", default=str(pathlib.Path(__file__).parent))
    parser.add_argument("--no-files", action="store_true",
                        help="只打印汇总，不写 JSON/CSV/MD")
    return parser.parse_args()


def select_symbols(args: argparse.Namespace) -> List[str]:
    if args.symbols.strip():
        raw = [item.strip() for item in args.symbols.split(",") if item.strip()]
    else:
        raw = DEFAULT_SYMBOLS[: max(1, min(args.limit, len(DEFAULT_SYMBOLS)))]
    result: List[str] = []
    for item in raw:
        security_id = normalize_symbol(item)
        if not security_id.startswith(("SH:", "SZ:", "BJ:")):
            raise SystemExit(f"无法识别证券代码：{item}")
        if security_id not in result:
            result.append(security_id)
    return result


def load_names(loader: DailyBarLoader,
               securities: List[str]) -> Dict[str, str]:
    """只读名称；失败时返回空表并在报告中标注，不影响回测。"""
    try:
        database = loader.collection.database
    except AttributeError:
        return {}
    queries = [{"market": sid[:2], "code": sid[3:]} for sid in securities]
    if not queries:
        return {}
    rows = database.stock_list.find(
        {"$or": queries},
        {"_id": 0, "market": 1, "code": 1, "name": 1},
        max_time_ms=15000)
    return {f"{row['market']}:{row['code']}": row.get("name") or ""
            for row in rows if row.get("market") and row.get("code")}


def signal_counts(signals) -> Dict[str, int]:
    counts = {key: 0 for key in SIGNAL_TYPES}
    for signal in signals:
        counts[signal.type] = counts.get(signal.type, 0) + 1
    return counts


def buy_and_hold(bars) -> float:
    return bars[-1].close / bars[0].close - 1 if bars and bars[0].close else 0.0


def buy_hold_drawdown(bars) -> float:
    if not bars:
        return 0.0
    peak = bars[0].close
    worst = 0.0
    for bar in bars:
        peak = max(peak, bar.close)
        if peak > 0:
            worst = max(worst, (peak - bar.close) / peak)
    return worst


def pct(value: Optional[float]) -> str:
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "—"
    return f"{value * 100:.2f}%"


def money(value: Optional[float]) -> str:
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "—"
    return f"{value:,.2f}"


def run_symbol(loader: DailyBarLoader, security_id: str,
               args: argparse.Namespace, names: Dict[str, str]) -> Dict[str, Any]:
    market, code = security_id.split(":")
    bars = loader.load(code, args.start, args.end, market=market)
    if len(bars) < MIN_BARS:
        raise DataUnavailable(
            f"{security_id} 仅 {len(bars)} 根 K 线，少于 {MIN_BARS} 根")
    engine = ChanEngine(ChanParams(zs_basis=args.basis))
    result = engine.analyze(bars)
    cfg = StrategyConfig(
        stop_mode=args.stop_mode,
        trail_pct=args.trail,
        stop_buffer=args.stop_buffer,
        use_stop_loss=args.stop_mode != "none",
    )
    backtest = run_backtest(result, cfg, bars)
    audit = audit_backtest(backtest, bars, result.signals, symbol=security_id)
    return {
        "security_id": security_id,
        "name": names.get(security_id, ""),
        "state": result.state,
        "bars": len(bars),
        "first_date": bars[0].dt.date().isoformat(),
        "last_date": bars[-1].dt.date().isoformat(),
        "buy_hold": buy_and_hold(bars),
        "buy_hold_max_drawdown": buy_hold_drawdown(bars),
        "signals": signal_counts(result.signals),
        "audit": audit.to_dict(),
        "round_trips": audit.round_trips,
    }


def aggregate(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {}
    returns = [row["audit"]["reported_metrics"]["total_return"] for row in rows]
    holds = [row["buy_hold"] for row in rows]
    draws = [row["audit"]["reported_metrics"]["max_drawdown"] for row in rows]
    closed = sum(row["audit"]["closed_round_trips"] for row in rows)
    open_count = sum(row["audit"]["open_round_trips"] for row in rows)
    fills = sum(row["audit"]["fills"] for row in rows)
    pnls = [trip.pnl for row in rows for trip in row["round_trips"]
            if trip.status == "closed" and trip.pnl is not None]
    wins = [pnl for pnl in pnls if pnl > 0]
    failures = [row["security_id"] for row in rows if not row["audit"]["passed"]]
    return {
        "symbols": len(rows),
        "mean_return": statistics.mean(returns),
        "median_return": statistics.median(returns),
        "mean_buy_hold": statistics.mean(holds),
        "mean_max_drawdown": statistics.mean(draws),
        "closed_round_trips": closed,
        "open_round_trips": open_count,
        "fills": fills,
        "win_rate_pooled": (len(wins) / len(pnls)) if pnls else 0.0,
        "audit_failures": len(failures),
        "failed_symbols": failures,
    }


def write_csv(path: pathlib.Path, rows: List[Dict[str, Any]]) -> None:
    fields = [
        "security_id", "name", "status", "signal_type", "signal_uid",
        "signal_dt", "signal_confirm_dt", "entry_dt", "entry_price",
        "entry_shares", "entry_amount", "entry_fee", "exit_dt", "exit_price",
        "exit_shares", "exit_amount", "exit_fee", "exit_reason", "pnl",
        "return_pct", "holding_days", "holding_bars", "mark_price",
        "unrealized_pnl",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            for trip in row["round_trips"]:
                item = trip.to_dict()
                item["name"] = row["name"]
                writer.writerow({key: item.get(key) for key in fields})


def to_markdown(report: Dict[str, Any]) -> str:
    meta = report["meta"]
    agg = report["aggregate"]
    lines = [
        "# 缠论回测逐笔台账与对账",
        "",
        f"- 生成时间：{meta['generated']}",
        f"- 数据源：`{meta['source']}`，复权口径 `{meta['adj_mode']}`",
        f"- 区间：{meta['start']} ~ {meta['end']}",
        f"- 参数：`zs_basis={meta['basis']}`、`stop_mode={meta['stop_mode']}`、"
        f"`trail_pct={meta['trail_pct']}`、`stop_buffer={meta['stop_buffer']}`",
        f"- 标的：{agg.get('symbols', 0)} 只；失败 {len(report['failures'])} 只",
        "",
        "## 汇总（单标的、全仓、等权平均）",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 平均策略收益 | {pct(agg.get('mean_return'))} |",
        f"| 收益中位数 | {pct(agg.get('median_return'))} |",
        f"| 平均买入持有 | {pct(agg.get('mean_buy_hold'))} |",
        f"| 平均最大回撤 | {pct(agg.get('mean_max_drawdown'))} |",
        f"| 已平仓回合 / 未平仓 | {agg.get('closed_round_trips', 0)} / {agg.get('open_round_trips', 0)} |",
        f"| 成交笔数（买+卖） | {agg.get('fills', 0)} |",
        f"| 逐笔胜率（合并） | {pct(agg.get('win_rate_pooled'))} |",
        f"| 对账未通过标的 | {agg.get('audit_failures', 0)} |",
        "",
        "> 胜率/盈亏比只统计已平仓回合；期末未平仓只计入净值，不计入胜率。",
        "> 平均持仓天数为自然日；年化按 K 线根数/252 计算。",
        "",
        "## 分标的",
        "",
        "| 证券 | 名称 | K线 | 信号 | 成交 | 已平/未平 | 策略收益 | 买入持有 | 回撤 | 胜率 | 盈亏比 | 对账 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        audit = row["audit"]
        metrics = audit["reported_metrics"]
        lines.append(
            f"| {row['security_id']} | {row['name'] or '未采集'} | {row['bars']} | "
            f"{sum(row['signals'].values())} | {audit['fills']} | "
            f"{audit['closed_round_trips']}/{audit['open_round_trips']} | "
            f"{pct(metrics['total_return'])} | {pct(row['buy_hold'])} | "
            f"{pct(metrics['max_drawdown'])} | {pct(metrics['win_rate'])} | "
            f"{metrics['profit_factor'] if metrics['profit_factor'] is not None else '—'} | "
            f"{'通过' if audit['passed'] else '未通过'} |")

    if report["failures"]:
        lines += ["", "## 读取/计算失败", "", "| 证券 | 原因 |", "|---|---|"]
        for item in report["failures"]:
            lines.append(f"| {item['security_id']} | {item['error']} |")

    failed = [row for row in report["rows"] if not row["audit"]["passed"]]
    lines += ["", "## 对账未通过明细", ""]
    if not failed:
        lines.append("全部标的所有对账项通过。")
    else:
        for row in failed:
            audit = row["audit"]
            lines.append(f"### {row['security_id']} {row['name'] or ''}".rstrip())
            for check in audit["checks"]:
                if not check["ok"]:
                    lines.append(
                        f"- `{check['name']}` 未通过：期望 {check['expected']}，"
                        f"实际 {check['actual']}（{check['detail']}）")
            for issue in audit["issues"]:
                lines.append(f"- 配对问题：{issue}")

    open_rows = [trip for row in report["rows"] for trip in row["round_trips"]
                 if trip.status == "open"]
    lines += ["", "## 期末未平仓", ""]
    if not open_rows:
        lines.append("无。")
    else:
        lines += ["| 证券 | 买入日 | 股数 | 成本（含费） | 最新价 | 浮盈 | 持仓自然日 |",
                  "|---|---|---|---|---|---|---|"]
        for trip in open_rows:
            lines.append(
                f"| {trip.security_id} | {trip.entry_dt:%Y-%m-%d} | "
                f"{trip.entry_shares} | {money(trip.entry_cost)} | "
                f"{money(trip.mark_price)} | {money(trip.unrealized_pnl)} | "
                f"{trip.holding_days} |")

    lines += [
        "",
        "## 数据与口径提示",
        "",
        "- 数据为 `stock_day` 原始价（`adj_mode=raw`，2020 起），未使用前复权；",
        "  长历史除权跳空会体现在收益中，不能当作前复权结果。",
        "- 信号只认 `dt_confirm`，`t` 收盘出信号、`t+1` 开盘成交；买入当日不可卖。",
        "- 涨跌停、整手、佣金/印花税/过户费/滑点均已计入；一字板与资金不足计入拒单。",
        "- 单标的等权平均不是组合回测，不代表共享资金、最大持仓数下的组合收益。",
        "- 股票池为当前清单，存在幸存者偏差；退市股修正未包含在本报告。",
        "- 逐笔明细见同名 JSON/CSV；CSV 为一行一个回合，JSON 含全部成交与对账项。",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    args = parse_args()
    securities = select_symbols(args)
    loader = DailyBarLoader()
    failures: List[Dict[str, str]] = []
    rows: List[Dict[str, Any]] = []
    try:
        names = load_names(loader, securities)
        for security_id in securities:
            try:
                rows.append(run_symbol(loader, security_id, args, names))
                row = rows[-1]
                print(f"{security_id} {row['name'] or '未采集'}："
                      f"{row['audit']['closed_round_trips']} 回合，"
                      f"{row['audit']['open_round_trips']} 未平，"
                      f"对账{'通过' if row['audit']['passed'] else '未通过'}",
                      flush=True)
            except Exception as exc:  # 保留真实原因，不伪造成功
                failures.append({"security_id": security_id,
                                 "error": f"{type(exc).__name__}: {exc}"})
                print(f"{security_id} 失败：{type(exc).__name__}: {exc}",
                      file=sys.stderr, flush=True)
    finally:
        loader.close()

    generated = datetime.now().isoformat(sep=" ", timespec="seconds")
    report = {
        "meta": {
            "generated": generated,
            "source": "quantaxis.stock_day",
            "adj_mode": "raw",
            "start": args.start,
            "end": args.end,
            "basis": args.basis,
            "stop_mode": args.stop_mode,
            "trail_pct": args.trail,
            "stop_buffer": args.stop_buffer,
            "min_bars": MIN_BARS,
            "symbols_requested": securities,
            "note": ("只读逐笔台账；单标的全仓等权平均，不是组合回测；"
                     "未平仓计入净值但不计入胜率。"),
        },
        "aggregate": aggregate(rows),
        "failures": failures,
        "rows": rows,
    }

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    outputs: List[str] = []
    if not args.no_files:
        out_dir = pathlib.Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        json_path = out_dir / f"chan_trades_{stamp}.json"
        csv_path = out_dir / f"chan_trades_{stamp}.csv"
        md_path = out_dir / f"chan_trades_{stamp}.md"
        json_path.write_text(
            json.dumps({**report,
                        "rows": [{key: value for key, value in row.items()
                                  if key != "round_trips"} for row in report["rows"]]},
                       ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")
        write_csv(csv_path, rows)
        md_path.write_text(to_markdown(report), encoding="utf-8")
        outputs = [str(json_path), str(csv_path), str(md_path)]

    print(json.dumps({
        "aggregate": report["aggregate"],
        "failures": failures,
        "outputs": outputs,
    }, ensure_ascii=False, indent=2))
    if not rows:
        return 1
    return 0 if report["aggregate"].get("audit_failures", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
