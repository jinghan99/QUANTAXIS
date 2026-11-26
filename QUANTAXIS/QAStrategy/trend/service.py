"""Trend ranking orchestration.

The service reads canonical QFQ bars through ``QAFetch.trend``, applies the
confirmed universe filters, calculates the three factors, ranks each board
independently and persists the result through ``QASU.trend``. It never runs
inside an HTTP handler and never modifies market collections.
"""
from __future__ import annotations

import threading
from collections import Counter
from datetime import date, timedelta

from QUANTAXIS.QAIndicator.trend.factors import compute_factors
from QUANTAXIS.QAStrategy.trend.contracts import (TrendQueryError,
                                                  TrendUnavailable)
from QUANTAXIS.QAStrategy.trend.params import (POOLS, PROFILE_ORDER, PROFILES,
                                               TrendProfile)
from QUANTAXIS.QAStrategy.trend.scoring import add_sync_tag, score_pool
from QUANTAXIS.QAStrategy.trend.universe import (REASON_LABELS, filter_security,
                                                 previous_trading_day)

BOARDS = ("all", "sh", "sz", "bj", "cyb", "kcb")
METHODOLOGY = {
    "long_60": [
        "因子 1：最近 60 个有效交易日 ln(收盘价) 回归斜率 × 250，截断到 [-2, 3] 后乘 R²",
        "因子 2：60 日带方向 Kaufman 效率比 sign(net) × |net| / path",
        "因子 3：Close>MA20、MA5>MA10>MA20、MA20>MA60、MA60(t)>MA60(t-5)，得分/4",
        "合成：100 × (0.45×PctRank(因子1) + 0.30×PctRank(因子2) + 0.25×因子3)，再做 3 日 EMA",
        "强趋势：进榜 75、出榜 65，并要求 slope>0、R²≥0.6、Close>MA20",
        "过滤在排名之前：上市≥120 日、ST/退市、停牌/缺口、20 日均成交额≥3000 万、一字板",
        "全部榜单默认剔除北交所；北交所只在“京证A股”单独排名",
        "前复权使用 dev-qfq-canonical；ST 与股票池为当前截面，不是历史 PIT",
    ],
    "launch_20": [
        "因子 1：最近 20 个有效交易日 ln(收盘价) 回归斜率 × 250，截断到 [-2, 3] 后乘 R²",
        "因子 2：20 日带方向 Kaufman 效率比 sign(net) × |net| / path",
        "因子 3：Close>MA5、MA5>MA10>MA20、MA20(t)>MA20(t-5)、MA5(t)>MA5(t-3)，得分/4",
        "合成：100 × (0.45×PctRank(因子1) + 0.30×PctRank(因子2) + 0.25×因子3)，再做 3 日 EMA",
        "强趋势：进榜 75、出榜 65，并要求 slope>0、R²≥0.6、Close>MA20",
        "过滤在排名之前：上市≥120 日、ST/退市、近 20 日停牌/缺口、20 日均成交额≥3000 万、一字板",
        "全部榜单默认剔除北交所；北交所只在“京证A股”单独排名",
        "20 日短周期换手更快、回撤风险更高，不是买入信号",
    ],
}


def _pool_stocks(stocks, pool: str):
    return [item for item in stocks
            if (item.get("market") == "BJ") == (pool == "bj")]


class TrendService:
    def __init__(self, reader, repository, environment: str = "dev",
                 profiles: dict[str, TrendProfile] | None = None,
                 max_workers: int = 4):
        self.reader = reader
        self.repository = repository
        self.environment = environment
        self.profiles = profiles or PROFILES
        self.max_workers = max(1, min(int(max_workers), 12))
        self._lock = threading.Lock()
        self._running = False

    # ------------------------------------------------------------- scheduling
    def run_if_due(self) -> dict:
        with self._lock:
            if self._running:
                return {"status": "skipped", "reason": "another trend run is active"}
            self._running = True
        try:
            return self._run_if_due()
        finally:
            with self._lock:
                self._running = False

    def _run_if_due(self) -> dict:
        try:
            as_of, coverage = self.reader.latest_as_of()
        except Exception as exc:
            return {"status": "skipped", "reason": f"{type(exc).__name__}: {exc}"}
        closed_day = self.reader.latest_closed_day().isoformat()
        if as_of < closed_day:
            return {"status": "skipped", "reason": "canonical data is older than the latest closed day",
                    "as_of_date": as_of, "latest_closed_day": closed_day}
        ready = self.reader.collection_ready(as_of)
        if not ready.get("ready"):
            return {"status": "skipped", "reason": ready.get("reason"),
                    "as_of_date": as_of, "task_status": ready.get("task_status")}
        total = self.reader.stock_total()
        covered = self.reader.canonical_coverage(as_of)
        if total <= 0 or covered / total < 0.9:
            return {"status": "skipped",
                    "reason": "canonical QFQ coverage is below 90%",
                    "as_of_date": as_of, "covered": covered, "stock_list": total}
        pending = []
        for board_kind in PROFILE_ORDER:
            for pool in POOLS:
                active = self.repository.active_run(board_kind, pool)
                if active:
                    return {"status": "skipped",
                            "reason": "another trend run is still active",
                            "run_id": active.get("run_id"),
                            "board_kind": board_kind, "pool": pool}
                latest = self.repository.latest_run(board_kind, pool)
                if (latest and latest.get("as_of_date") == as_of
                        and latest.get("status") in ("completed", "partial")):
                    continue
                pending.append((board_kind, pool))
        if not pending:
            return {"status": "skipped", "reason": "today's trend scores already finished",
                    "as_of_date": as_of}
        kinds = tuple(sorted({item[0] for item in pending},
                             key=PROFILE_ORDER.index))
        return self.run(as_of=as_of, dry_run=False, board_kinds=kinds)

    # ---------------------------------------------------------------- compute
    def run(self, as_of: str | None = None, dry_run: bool = False,
            board_kinds: tuple[str, ...] | list[str] | None = None,
            force: bool = False) -> dict:
        if as_of is None:
            as_of, _ = self.reader.latest_as_of()
        try:
            date.fromisoformat(as_of)
        except (TypeError, ValueError):
            raise TrendQueryError("as_of must be YYYY-MM-DD")
        kinds = tuple(board_kinds or PROFILE_ORDER)
        for kind in kinds:
            if kind not in self.profiles:
                raise TrendQueryError("board_kind must be long_60 or launch_20")
        if not dry_run:
            self.repository.initialize()
            self.repository.expire_stale_runs()

        stocks = self.reader.stock_list()
        metadata = self.reader.canonical_metadata()
        total = len(stocks)
        calendar = self.reader.calendar(
            (date.fromisoformat(as_of) - timedelta(days=500)).isoformat(),
            as_of,
        )
        if not calendar or calendar[-1] != as_of:
            raise TrendUnavailable(
                f"trading calendar does not cover {as_of}; trend scores cannot be built")
        if len(calendar) < 2:
            raise TrendUnavailable("trading calendar is too short")
        previous_day = previous_trading_day(calendar, as_of)
        bar_start = calendar[max(0, len(calendar) - 80)]
        bars = self.reader.load_bars(stocks, bar_start, as_of,
                                     workers=self.max_workers)

        results = []
        long_sync_sets: dict[str, set[str]] = {}
        for board_kind in kinds:
            profile = self.profiles[board_kind]
            for pool in POOLS:
                pool_stocks = _pool_stocks(stocks, pool)
                rows, excluded = self._build_rows(
                    pool_stocks, metadata, bars, calendar, profile, as_of)
                previous = self.repository.previous_run(board_kind, pool, as_of)
                use_history = bool(
                    previous and previous.get("as_of_date") == previous_day)
                previous_scores = (self.repository.scores_map(previous)
                                   if use_history else {})
                scored = score_pool(rows, profile, previous_scores, use_history)

                if board_kind == "launch_20":
                    sync_set = long_sync_sets.get(pool)
                    if sync_set is None:
                        latest_long = self.repository.latest_run("long_60", pool)
                        sync_set = {
                            security_id for security_id, row
                            in self.repository.scores_map(latest_long).items()
                            if row.get("in_strong_list")
                        }
                    add_sync_tag(scored, [{"security_id": sid,
                                           "in_strong_list": True}
                                          for sid in sync_set])
                if board_kind == "long_60":
                    long_sync_sets[pool] = {
                        row["security_id"] for row in scored
                        if row.get("in_strong_list")
                    }

                summary = {
                    "stock_list_count": len(pool_stocks),
                    "market_stock_list": total,
                    "eligible_count": len(rows),
                    "scored_count": len(scored),
                    "strong_count": sum(1 for row in scored if row.get("in_strong_list")),
                    "excluded_counts": dict(excluded),
                    "history": {
                        "ema_days": 1 if use_history else 0,
                        "hysteresis_available": use_history,
                        "previous_as_of": (previous or {}).get("as_of_date"),
                    },
                    "params": profile.to_dict(),
                    "params_version": profile.params_version,
                    "params_hash": profile.params_hash,
                    "snapshot_id": self.reader.snapshot_id,
                    "coverage": {"stock_list": total},
                }
                if dry_run:
                    results.append({
                        "board_kind": board_kind,
                        "pool": pool,
                        **summary,
                    })
                    continue
                run_id = self.repository.write_run_start(
                    as_of, board_kind, pool,
                    {"params_version": profile.params_version,
                     "params_hash": profile.params_hash,
                     "snapshot_id": self.reader.snapshot_id,
                     **profile.to_dict()},
                )
                status = "completed" if scored else "failed"
                if not scored:
                    summary["error"] = "no security passed the filters"
                try:
                    written = self.repository.write_scores(
                        scored, as_of, board_kind, pool, run_id)
                    self.repository.write_run_finish(
                        run_id, status, {**summary, "written_count": written},
                        error=summary.get("error") if status == "failed" else None)
                except Exception as exc:
                    written = 0
                    status = "failed"
                    summary["error"] = f"{type(exc).__name__}: {exc}"
                    self.repository.write_run_finish(
                        run_id, "failed", summary, error=summary["error"])
                results.append({
                    "board_kind": board_kind,
                    "pool": pool,
                    "run_id": run_id,
                    "status": status,
                    "written_count": written,
                    **summary,
                })
        return {"status": "completed", "as_of_date": as_of,
                "dry_run": bool(dry_run), "boards": results}

    def _build_rows(self, pool_stocks, metadata, bars, calendar,
                    profile: TrendProfile, as_of: str):
        rows = []
        excluded = Counter()
        for stock in pool_stocks:
            security_id = stock["security_id"]
            summary = dict(metadata.get(security_id) or {})
            if summary:
                summary["name"] = stock.get("name") or ""
                summary["market"] = stock.get("market")
                summary["code"] = stock.get("code")
            security_bars = bars.get(security_id, [])
            eligible, reason, details = filter_security(
                summary, security_bars, calendar, profile, as_of)
            if not eligible:
                excluded[reason or "unknown"] += 1
                continue
            closes = [
                float(bar["close"]) for bar in security_bars
                if bar.get("date") and bar["date"] <= as_of
                and bar.get("close") is not None
            ]
            if not closes:
                excluded["insufficient_bars"] += 1
                continue
            factors, why = compute_factors(closes, profile)
            if factors is None:
                excluded[why or "factor_insufficient"] += 1
                continue
            rows.append({
                "security_id": security_id,
                "market": stock.get("market"),
                "code": stock.get("code"),
                "name": stock.get("name") or "",
                "board": details["board"],
                "close": closes[-1],
                "amount20": details["amount20"],
                "suspended_days": details["suspended_days"],
                "gap_days": details["gap_days"],
                "one_word_days": details["one_word_days"],
                "listing_days": details["listing_days"],
                "filter_status": "eligible",
                "filter_reason": None,
                **factors,
            })
        return rows, excluded

    # ------------------------------------------------------------------- read
    @staticmethod
    def _public_item(row: dict) -> dict:
        return {
            "rank": row.get("rank"),
            "security_id": row.get("security_id"),
            "market": row.get("market"),
            "code": row.get("code"),
            "name": row.get("name"),
            "board": row.get("board"),
            "trend_score": row.get("trend_score"),
            "raw_score": row.get("raw_score"),
            "ema3_score": row.get("ema3_score"),
            "strong": bool(row.get("strong")),
            "in_strong_list": bool(row.get("in_strong_list")),
            "strong_entry": bool(row.get("strong_entry")),
            "close": row.get("close"),
            "amount20": row.get("amount20"),
            "ma5": row.get("ma5"),
            "ma10": row.get("ma10"),
            "ma20": row.get("ma20"),
            "ma60": row.get("ma60"),
            "suspended_days": row.get("suspended_days"),
            "gap_days": row.get("gap_days"),
            "one_word_days": row.get("one_word_days"),
            "tags": row.get("tags") or [],
            "factors": {
                "slope_annual": row.get("slope_annual"),
                "slope_annual_raw": row.get("slope_annual_raw"),
                "r2": row.get("r2"),
                "er": row.get("er"),
                "ma_score": row.get("ma_score"),
                "f1": row.get("f1"),
                "f2": row.get("f2"),
                "f3": row.get("f3"),
                "f1_rank": row.get("f1_rank"),
                "f2_rank": row.get("f2_rank"),
            },
        }

    def ranking(self, board_kind: str = "long_60", board: str = "all",
                limit: int = 50, offset: int = 0, min_score: float = 0.0,
                strong_only: bool = False) -> dict:
        if board_kind not in self.profiles:
            raise TrendQueryError("board_kind must be long_60 or launch_20")
        if board not in BOARDS:
            raise TrendQueryError("board must be all, sh, sz, bj, cyb or kcb")
        try:
            limit = int(limit)
            offset = int(offset)
            min_score = float(min_score)
        except (TypeError, ValueError):
            raise TrendQueryError("limit, offset and min_score must be numeric")
        if not 1 <= limit <= 200:
            raise TrendQueryError("limit must be 1..200")
        if not 0 <= offset <= 100000:
            raise TrendQueryError("offset must be 0..100000")
        if not 0 <= min_score <= 100:
            raise TrendQueryError("min_score must be 0..100")
        profile = self.profiles[board_kind]
        pool = "bj" if board == "bj" else "main"
        run = self.repository.latest_run(board_kind, pool)
        if not run:
            raise TrendUnavailable(
                f"{profile.label}尚未计算；请先运行每日趋势任务或 CLI")
        items, total = self.repository.ranking(
            run, board=board, min_score=min_score,
            strong_only=bool(strong_only), limit=limit, offset=offset)
        latest_date = self.repository.latest_data_date()
        stale = bool(latest_date and run.get("as_of_date") < latest_date)
        public_items = [self._public_item(item) for item in items]
        return {
            "as_of": run.get("as_of_date"),
            "computed_at": run.get("finished_at"),
            "run_id": run.get("run_id"),
            "status": run.get("status"),
            "stale": stale,
            "latest_data_date": latest_date,
            "board_kind": board_kind,
            "label": profile.label,
            "window": profile.window,
            "min_bars": profile.min_bars,
            "snapshot_id": run.get("snapshot_id"),
            "params": run.get("params") or profile.to_dict(),
            "universe": {
                "stock_list": run.get("stock_list_count"),
                "market_stock_list": (run.get("coverage") or {}).get("stock_list"),
                "eligible": run.get("eligible_count"),
                "scored": run.get("scored_count"),
                "strong": run.get("strong_count"),
                "excluded": run.get("excluded_counts") or {},
                "excluded_labels": {
                    key: REASON_LABELS.get(key, key)
                    for key in (run.get("excluded_counts") or {})
                },
            },
            "history": run.get("history") or {},
            "ranking": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "items": public_items,
            },
            "methodology": METHODOLOGY.get(board_kind, []),
            "warning": ("20 日短周期榜单换手更快、回撤风险更高，不是买入信号"
                        if board_kind == "launch_20" else ""),
            "units": {"price": "CNY", "amount": "CNY"},
        }
