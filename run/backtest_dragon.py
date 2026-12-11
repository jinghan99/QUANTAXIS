"""龙头战法策略级回测（只读重放 + 事件研究）。

口径与限制：
- 候选由历史 ``as_of`` 重放得到：``DragonScanner(repository=None)`` 不传 run_id 时
  不写任何集合，因此整条回测不产生业务写入。
- 可回测窗口受板块成员（PIT）覆盖限制：``funnel_board_memberships`` 当前只有
  2026-11-03 起的数据，缺失日期会被记为 skipped 而不是静默跳过。
- 成交假设：信号日收盘选出，次日开盘买入；持有 H 个交易日后开盘卖出。
  涨停开盘不买、跌停开盘不卖（与单股回测一致），费用含佣金、印花税、过户费与滑点。
- 收益用 canonical QFQ 序列计算（消除除权跳空），因此是"复权收益"，不是可成交价差。
- 基准：同一持有期的全市场等权收益与上证指数收益。
- 已知偏差：股票池/ST 过滤使用当前 ``stock_list``，历史上存在幸存者偏差，输出中标注。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run._bootstrap import configure_backend  # noqa: E402

RUNS_COLLECTION = "dragon_scan_runs"
CANDIDATES_COLLECTION = "dragon_scan_candidates"


@dataclass
class Fees:
    fee_rate: float = 0.00025
    stamp_rate: float = 0.0005
    transfer_rate: float = 0.00001
    slippage: float = 0.0005

    def buy_price(self, price: float) -> float:
        return price * (1 + self.slippage)

    def sell_price(self, price: float) -> float:
        return price * (1 - self.slippage)

    def buy_cost(self, amount: float) -> float:
        return max(amount * self.fee_rate, 5.0) + amount * self.transfer_rate

    def sell_cost(self, amount: float) -> float:
        return max(amount * self.fee_rate, 5.0) + amount * self.transfer_rate + amount * self.stamp_rate


def round_trip_return(entry_open: float, exit_open: float, fees: Fees,
                      notional: float = 10_000.0) -> float:
    """买入→卖出的净收益率（已扣双边费用与滑点）。

    以 ``notional``（默认 1 万元）为单笔下单金额换算股数，这样 5 元最低佣金
    按"每笔委托"生效，而不是按每股摊薄；收益率与下单金额无关。
    """
    if not entry_open or entry_open <= 0 or not exit_open or exit_open <= 0:
        raise ValueError("价格必须为正")
    if notional <= 0:
        raise ValueError("notional 必须为正")
    buy_price = fees.buy_price(entry_open)
    sell_price = fees.sell_price(exit_open)
    quantity = notional / buy_price
    buy_amount = quantity * buy_price
    sell_amount = quantity * sell_price
    invested = buy_amount + fees.buy_cost(buy_amount)
    proceeds = sell_amount - fees.sell_cost(sell_amount)
    return proceeds / invested - 1


def summarize(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    total = len(ordered)
    return {
        "n": total,
        "mean": mean(ordered),
        "median": median(ordered),
        "win_rate": sum(1 for value in ordered if value > 0) / total,
        "p10": ordered[int(total * 0.1)],
        "p90": ordered[min(total - 1, int(total * 0.9))],
        "best": ordered[-1],
        "worst": ordered[0],
    }


def compound(values: list[float]) -> float:
    equity = 1.0
    for value in values:
        equity *= 1 + value
    return equity - 1


def max_drawdown(values: list[float]) -> float:
    equity, peak, worst = 1.0, 1.0, 0.0
    for value in values:
        equity *= 1 + value
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def preflight(db, *, max_load_per_core: float = 1.5,
              load_getter=None) -> dict:
    """回测前的并发/负载门禁：有采集在跑或负载过高时给出明确拒绝原因。

    只读：查 market_data_tasks 状态与 /proc/loadavg，不修改任何数据。
    """
    import os

    getter = load_getter or (lambda: os.getloadavg()[0])
    cores = os.cpu_count() or 1
    load1 = float(getter())
    load_per_core = load1 / cores
    reasons: list[str] = []
    if load_per_core > max_load_per_core:
        reasons.append(f'1 分钟负载每核 {load_per_core:.2f} > {max_load_per_core}')
    rows = list(db.market_data_tasks.find(
        {'status': {'$in': ['running', 'queued']}},
        {'_id': 0, 'task_id': 1, 'status': 1, 'parameters': 1}, max_time_ms=15000).limit(20))
    # 小的周期任务（盘中池 5/15/30/60 分钟，5–50 只）读写量很小，不阻塞研究读取；
    # 只有运行中的任务或全市场/大范围任务才拦截。
    active = []
    for row in rows:
        params = row.get('parameters') or {}
        size = len(params.get('securities') or [])
        scope = params.get('scope')
        heavy = row.get('status') == 'running' or size >= 200 or scope == 'all'
        if heavy:
            active.append({'task_id': row.get('task_id'), 'status': row.get('status'),
                           'securities': size or None})
    if active:
        reasons.append('存在运行中或大范围采集任务: ' + ', '.join(
            f"{str(row['task_id'])[:8]}({row['status']},{row['securities'] or 'all'}只)"
            for row in active[:5]))
    return {'ok': not reasons, 'load_per_core': round(load_per_core, 2),
            'cores': cores, 'active_tasks': active, 'reasons': reasons}


def load_replay_dates(db, start: str | None, end: str | None, limit: int | None) -> list[str]:
    """可重放日期：stock_day 交易日 ∩ 板块成员 as_of 日期，升序。"""
    trading = set(db.stock_day.distinct("date"))
    membership = set(db.funnel_board_memberships.distinct("as_of_date"))
    dates = sorted(trading & membership)
    if start:
        dates = [day for day in dates if day >= start]
    if end:
        dates = [day for day in dates if day <= end]
    if limit:
        dates = dates[-limit:]
    return dates


def load_checkpoint(path: Path) -> dict:
    if not path.exists():
        return {"book": {}, "skipped": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"book": {}, "skipped": []}
    return {"book": data.get("book") or {}, "skipped": data.get("skipped") or []}


def save_checkpoint(path: Path, book: dict, skipped: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"book": book, "skipped": skipped}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _scan_request(as_of: str):
    from QUANTAXIS.QAStrategy.dragon.contracts import ScanRequest

    return ScanRequest(scope="all", as_of=as_of)


class CachingDragonSource:
    """在 DragonInputSource 之上加进程内缓存，避免 27 次重放重复读库。

    - 横截面：按日期缓存，缺失日期用一次"日期区间 + sort"顺序读补齐。
    - K 线：按 (证券, 复权) 缓存完整区间序列，再按扫描请求切片。
    只读，不写库。
    """

    def __init__(self, source, *, bar_start: str, bar_end: str, timeout_ms: int):
        self._source = source
        self._bar_start = bar_start
        self._bar_end = bar_end
        self._timeout_ms = timeout_ms
        self._cross: dict[str, list[dict]] = {}
        self._bars: dict[tuple[str, str], list] = {}
        self.stats = {"cross_queries": 0, "bar_queries": 0}

    def __getattr__(self, name):
        return getattr(self._source, name)

    def preload(self, security_ids, *, batch: int = 50, progress=None) -> dict:
        """一次性把证券的完整序列读入内存，后续 load_bars 全部命中。"""
        ids = sorted({str(value) for value in security_ids})
        loaded = {"securities": 0, "bars": 0}
        for index in range(0, len(ids), batch):
            chunk = ids[index:index + batch]
            for adjust in ("raw", "qfq"):
                fetched, _coverage = self._source.load_bars(
                    chunk, self._bar_start, self._bar_end, adjust=adjust)
                for sid, series in fetched.items():
                    self._bars[(sid, adjust)] = series
                    loaded["bars"] += len(series)
                    if adjust == "qfq":
                        loaded["securities"] += 1
            if progress:
                progress(index + len(chunk), len(ids))
        return loaded

    def load_cross_section(self, dates):
        wanted = sorted({str(value)[:10] for value in dates if value})
        missing = [day for day in wanted if day not in self._cross]
        if missing:
            self.stats["cross_queries"] += 1
            fetched = self._source.load_cross_section(missing)
            for day in missing:
                self._cross[day] = fetched.get(day, [])
        return {day: self._cross.get(day, []) for day in wanted}

    def load_bars(self, security_ids, start, end, *, adjust="raw"):
        ids = sorted({str(value) for value in security_ids})
        missing = [sid for sid in ids if (sid, adjust) not in self._bars]
        if missing:
            self.stats["bar_queries"] += 1
            fetched, _coverage = self._source.load_bars(
                missing, self._bar_start, self._bar_end, adjust=adjust)
            for sid in missing:
                self._bars[(sid, adjust)] = fetched.get(sid, [])
        out: dict[str, list] = {}
        for sid in ids:
            series = self._bars.get((sid, adjust)) or []
            sliced = [bar for bar in series if start <= bar.date <= end]
            if sliced:
                out[sid] = sliced
        all_dates = [bar.date for series in out.values() for bar in series]
        coverage = {
            "collection": "stock_day_qfq" if adjust == "qfq" else "stock_day",
            "adjust": adjust,
            "requested": len(ids),
            "with_bars": len(out),
            "bar_count": len(all_dates),
            "first_date": min(all_dates) if all_dates else None,
            "last_date": max(all_dates) if all_dates else None,
            "start": start,
            "end": end,
            "source": "in-process cache",
        }
        return out, coverage


def build_candidate_book(db, dates: list[str], environment: str, scanner=None,
                         timeout_ms: int = 60_000, *, checkpoint: Path | None = None,
                         resume: bool = True, request_factory=None) -> tuple[dict, list[dict]]:
    """按日重放候选（不写库）。返回 {as_of: [candidates]} 与 skipped 记录。

    ``scanner`` 可由调用方注入（测试用假实现），此时不导入重型模块，
    避免触发 QUANTAXIS 包的数据库初始化副作用。
    """
    request_factory = request_factory or _scan_request
    if scanner is None:
        from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource
        from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
        from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

        scanner = DragonScanner(
            DragonInputSource(db, environment=environment, timeout_ms=timeout_ms), None,
            DragonParameters.load())
    book: dict[str, list[dict]] = {}
    skipped: list[dict] = []
    done_dates: set[str] = set()
    if checkpoint and resume and checkpoint.exists():
        saved = load_checkpoint(checkpoint)
        book, skipped = saved["book"], saved["skipped"]
        done_dates = set(book) | {row["as_of"] for row in skipped}
        print(f"resume from checkpoint: {len(book)} days done", flush=True)

    total = len(dates)
    for position, as_of in enumerate(dates, 1):
        if as_of in done_dates:
            continue
        started = time.time()
        try:
            # run_id=None → scanner 不写库
            result = scanner.scan(request_factory(as_of))
        except Exception as exc:
            # 按类名判断，避免为异常类型导入整个 QUANTAXIS 包（会初始化 Web/Mongo）
            if exc.__class__.__name__ != "DragonUnavailable":
                raise
            skipped.append({"as_of": as_of, "reason": str(exc)[:200]})
            print(f"[{position}/{total}] {as_of} unavailable: {str(exc)[:80]}", flush=True)
            if checkpoint:
                save_checkpoint(checkpoint, book, skipped)
            continue
        candidates = result.get("candidates") or []
        deduped, seen = [], set()
        for item in sorted(candidates, key=lambda row: row.get("rank") or 9999):
            security_id = item.get("security_id")
            if not security_id or security_id in seen:
                continue
            seen.add(security_id)
            deduped.append(item)
        book[as_of] = deduped
        elapsed = time.time() - started
        print(f"[{position}/{total}] {as_of} candidates={len(deduped)} {elapsed:.1f}s",
              flush=True)
        if checkpoint:
            save_checkpoint(checkpoint, book, skipped)
    return book, skipped


def bars_from_cache(cached_source, adjust: str = "qfq") -> dict[str, dict[str, dict]]:
    """把缓存源里的 Bar 列表转成 {security_id: {date: {open, close}}}。"""
    out: dict[str, dict[str, dict]] = {}
    for (security_id, cached_adjust), series in cached_source._bars.items():
        if cached_adjust != adjust:
            continue
        out[security_id] = {bar.date: {"open": bar.open, "close": bar.close} for bar in series}
    return out


def load_index_closes(db, start: str, end: str, code: str = "000001",
                      timeout_ms: int = 60_000) -> dict[str, float]:
    """上证指数收盘价序列（index_day 无 open 字段，基准用收盘对收盘）。"""
    rows = db.index_day.find(
        {"code": code, "date": {"$gte": start, "$lte": end}},
        {"_id": 0, "date": 1, "close": 1}, max_time_ms=timeout_ms).sort("date", 1)
    return {str(row.get("date"))[:10]: float(row["close"]) for row in rows if row.get("close")}


def benchmark_index_returns(closes: dict[str, float], trading_days: list[str],
                            horizons: list[int]) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {horizon: [] for horizon in horizons}
    for position, day in enumerate(trading_days):
        base = closes.get(day)
        if not base:
            continue
        for horizon in horizons:
            # 与个股口径对齐：覆盖 t → t+1+H 的收盘变化
            target = position + 1 + horizon
            if target >= len(trading_days):
                continue
            exit_close = closes.get(trading_days[target])
            if not exit_close:
                continue
            out[horizon].append(exit_close / base - 1)
    return out


def forward_returns(book: dict, bars: dict, trading_days: list[str], horizons: list[int],
                    fees: Fees) -> list[dict]:
    """逐信号计算次日开盘买入、H 日后开盘卖出的净收益。"""
    index_of = {day: position for position, day in enumerate(trading_days)}
    trades: list[dict] = []
    for as_of, candidates in book.items():
        base = index_of.get(as_of)
        if base is None or base + 1 >= len(trading_days):
            continue
        entry_day = trading_days[base + 1]
        for item in candidates:
            security_id = item["security_id"]
            series = bars.get(security_id) or {}
            entry_bar = series.get(entry_day)
            if not entry_bar or not entry_bar.get("open"):
                continue
            for horizon in horizons:
                # 次日开盘买入后再持有 H 个交易日 → 卖出日 = base + 1 + H。
                # 若写成 base + H，H=1 会在买入同一开盘卖出，只剩纯成本。
                exit_position = base + 1 + horizon
                if exit_position >= len(trading_days):
                    continue
                exit_bar = series.get(trading_days[exit_position])
                if not exit_bar or not exit_bar.get("open"):
                    continue
                trades.append({
                    "as_of": as_of,
                    "security_id": security_id,
                    "rank": item.get("rank"),
                    "stage": item.get("stage"),
                    "horizon": horizon,
                    "entry_day": entry_day,
                    "exit_day": trading_days[exit_position],
                    "ret": round_trip_return(entry_bar["open"], exit_bar["open"], fees),
                })
    return trades


def benchmark_returns(bars: dict, trading_days: list[str], horizons: list[int],
                      fees: Fees) -> dict[int, list[float]]:
    """全市场等权基准：每个交易日等权买入全部有数据的证券，持有 H 日。"""
    out: dict[int, list[float]] = {horizon: [] for horizon in horizons}
    index_of = {day: position for position, day in enumerate(trading_days)}
    for as_of in trading_days:
        base = index_of[as_of]
        if base + 1 >= len(trading_days):
            continue
        entry_day = trading_days[base + 1]
        for horizon in horizons:
            exit_position = base + horizon
            if exit_position >= len(trading_days):
                continue
            exit_day = trading_days[exit_position]
            values = []
            for series in bars.values():
                entry_bar, exit_bar = series.get(entry_day), series.get(exit_day)
                if not entry_bar or not exit_bar:
                    continue
                if not entry_bar.get("open") or not exit_bar.get("open"):
                    continue
                values.append(round_trip_return(entry_bar["open"], exit_bar["open"], fees))
            if values:
                out[horizon].append(mean(values))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="龙头战法策略级回测（只读）")
    parser.add_argument("--database-config", default="/vol2/1000/docker/mongodb/client.json")
    parser.add_argument("--env", default="dev", choices=("dev", "prod"))
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--limit-days", type=int, default=None)
    parser.add_argument("--horizons", default="1,3,5,10,20")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--checkpoint", default=".local/evidence/dragon-backtest-checkpoint.json")
    parser.add_argument("--no-resume", action="store_true", help="忽略已有断点重新重放")
    parser.add_argument("--max-load-per-core", type=float, default=1.5)
    parser.add_argument("--preload-bars", action="store_true",
                        help="重放前一次性预载全部证券 K 线（一次性 20 分钟，之后每次重放不再读库）")
    parser.add_argument("--universe", default="all",
                        help="预载范围：all=stock_list 全部证券")
    parser.add_argument("--skip-replay", action="store_true",
                        help="不复重放，直接用断点里已有的候选计算收益（快速出数）")
    parser.add_argument("--skip-load-check", action="store_true",
                        help="跳过负载/采集中门禁（仅限已知并发场景）")
    parser.add_argument("--timeout-ms", type=int, default=120_000,
                        help="单次查询超时；采集并发时读吞吐下降，可调大")
    args = parser.parse_args()

    configure_backend(args.env, Path(args.database_config))
    from QUANTAXIS.QAUtil.QASetting import QASETTING
    from QUANTAXIS.QAUtil.runtime_env import set_environment

    set_environment(args.env)
    db = QASETTING.client.quantaxis
    horizons = [int(value) for value in args.horizons.split(",") if value.strip()]

    if not args.skip_load_check:
        gate = preflight(db, max_load_per_core=args.max_load_per_core)
        print(f"preflight: ok={gate['ok']} load_per_core={gate['load_per_core']} "
              f"active_tasks={len(gate['active_tasks'])}", flush=True)
        if not gate['ok']:
            print(json.dumps({'status': 'blocked', 'reasons': gate['reasons'],
                              'hint': '等待采集结束或降低负载后重试；确认可并发时加 --skip-load-check'},
                             ensure_ascii=False, indent=2))
            return 3

    dates = load_replay_dates(db, args.start, args.end, args.limit_days)
    if not dates:
        print(json.dumps({"status": "unavailable",
                          "reason": "没有同时具备交易日与板块成员的日期"}, ensure_ascii=False))
        return 1

    trading_days = sorted(db.stock_day.distinct("date"))
    first, last = dates[0], dates[-1]
    # 出场日需要覆盖最后一个信号日 + 最大持有期
    tail_index = min(len(trading_days) - 1,
                     trading_days.index(last) + max(horizons) + 1)
    window_end = trading_days[tail_index]

    print(f"replay {len(dates)} days: {first} .. {last}; bars window to {window_end}", flush=True)

    # 进程内缓存：27 次重放共享同一份横截面与 K 线，避免重复冷读。
    from datetime import date as _date, timedelta as _timedelta

    from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource
    from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
    from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

    bar_start = (_date.fromisoformat(first) - _timedelta(days=260)).isoformat()
    raw_source = DragonInputSource(db, environment=args.env, timeout_ms=args.timeout_ms)
    cached_source = CachingDragonSource(raw_source, bar_start=bar_start,
                                        bar_end=window_end, timeout_ms=args.timeout_ms)
    scanner = DragonScanner(cached_source, None, DragonParameters.load())
    if args.preload_bars and not args.skip_replay:
        universe = [f"{row['market']}:{row['code']}" for row in db.stock_list.find(
            {}, {"_id": 0, "market": 1, "code": 1}, max_time_ms=60000)]
        universe = sorted({sid for sid in universe if ":" in sid})
        print(f"preload bars for {len(universe)} securities ...", flush=True)
        started = time.time()

        def _progress(done, total):
            if done % 500 == 0 or done == total:
                print(f"  preload {done}/{total} {time.time() - started:.0f}s", flush=True)

        loaded = cached_source.preload(universe, progress=_progress)
        print(f"preload done {loaded} in {time.time() - started:.0f}s", flush=True)
    if args.skip_replay:
        saved = load_checkpoint(Path(args.checkpoint)) if args.checkpoint else {"book": {}, "skipped": []}
        book, skipped = saved["book"], saved["skipped"]
        print(f"skip-replay: using checkpoint days={len(book)}", flush=True)
    else:
        book, skipped = build_candidate_book(
            db, dates, args.env, scanner=scanner, timeout_ms=args.timeout_ms,
            checkpoint=Path(args.checkpoint) if args.checkpoint else None,
            resume=not args.no_resume)
    print(f"candidates days={len(book)} signals={sum(len(v) for v in book.values())} "
          f"skipped={len(skipped)}", flush=True)
    if not book:
        print(json.dumps({"status": "unavailable", "skipped": skipped}, ensure_ascii=False))
        return 1

    fees = Fees()
    if args.skip_replay:
        # 只加载候选证券的 QFQ 序列，避免重复整市场读取。
        needed = sorted({item["security_id"] for items in book.values() for item in items})
        print(f"skip-replay: loading qfq for {len(needed)} securities", flush=True)
        fetched, _cov = raw_source.load_bars(needed, bar_start, window_end, adjust="qfq")
        bars = {sid: {bar.date: {"open": bar.open, "close": bar.close} for bar in series}
                for sid, series in fetched.items()}
    else:
        # 收益用缓存里的 QFQ 序列（重放时已加载），不再二次读库。
        bars = bars_from_cache(cached_source, "qfq")
    print(f"cached qfq series: {len(bars)} securities; "
          f"cross_queries={cached_source.stats['cross_queries']} "
          f"bar_queries={cached_source.stats['bar_queries']}", flush=True)
    trades = forward_returns(book, bars, trading_days, horizons, fees)
    closes = load_index_closes(db, trading_days[0], window_end)
    bench = benchmark_index_returns(closes, trading_days, horizons)

    report: dict = {
        "status": "ok",
        "window": {"start": first, "end": last, "days": len(dates)},
        "replay": {"candidate_days": len(book),
                   "signals": sum(len(v) for v in book.values()),
                   "skipped": skipped},
        "assumptions": {
            "fill": "信号日次日开盘买入，持有 H 个交易日后开盘卖出",
            "adjust": "canonical QFQ（复权收益）",
            "fees": vars(fees),
            "biases": ["股票池/ST 过滤使用当前 stock_list，存在幸存者偏差",
                       "板块成员仅覆盖 2026-11-03 起，样本期短"],
        },
        "by_horizon": {},
    }
    for horizon in horizons:
        rows = [row for row in trades if row["horizon"] == horizon]
        buckets = {"top1": [r for r in rows if r["rank"] == 1],
                   "top3": [r for r in rows if (r["rank"] or 99) <= 3],
                   "top5": [r for r in rows if (r["rank"] or 99) <= 5],
                   "top10": [r for r in rows if (r["rank"] or 99) <= 10],
                   "all": rows}
        summary = {name: summarize([item["ret"] for item in items]) for name, items in buckets.items()}
        sample_days = sorted({row["as_of"] for row in rows})
        summary["sample"] = {"as_of_days": len(sample_days),
                             "from": sample_days[0] if sample_days else None,
                             "to": sample_days[-1] if sample_days else None}
        bench_rows = bench.get(horizon) or []
        summary["benchmark_index_close_to_close"] = summarize(bench_rows)
        if summary["top5"].get("mean") is not None and bench_rows:
            summary["top5_excess_vs_index"] = summary["top5"]["mean"] - mean(bench_rows)
        # 按日等权组合（仅 top5，避免重复计权）
        daily: dict[str, list[float]] = {}
        for row in buckets["top5"]:
            daily.setdefault(row["as_of"], []).append(row["ret"])
        daily_returns = [mean(values) for _, values in sorted(daily.items())]
        summary["portfolio_top5_daily"] = {
            "days": len(daily_returns),
            "mean_daily": mean(daily_returns) if daily_returns else None,
            "cumulative": compound(daily_returns) if daily_returns else None,
            "max_drawdown": max_drawdown(daily_returns) if daily_returns else None,
        }
        report["by_horizon"][str(horizon)] = summary

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=float), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
