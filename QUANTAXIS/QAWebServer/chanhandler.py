"""缠论 HTTP 端点。

只读（图表/表格/信号榜）：

- ``GET /chan/chart?symbol=SH600000&freq=D|W|M|60m&start=...&end=...&basis=bi&adjust=raw|qfq``
- ``GET /chan/table?symbol=...&limit=500&offset=0``
- ``GET /chan/hot?limit=120&window=10&basis=bi``
- ``GET /chan/insight?symbol=...&start=...&end=...&basis=bi``（事件/提醒/单股资金回测/1-20 日概率）

用户写入（仅点击时单文档操作，集合 ``chan_watchlist``）：

- ``GET|POST|DELETE /chan/watchlist``

结构计算归 ``QAIndicator``，行情读取归 ``QAFetch``，自选持久化归 ``QASU``。
"""
from __future__ import annotations

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional, Sequence, Tuple

from tornado.web import HTTPError

from .basehandles import QABaseHandler
from .chan.hot import DEFAULT_LIMIT, DEFAULT_WINDOW, MAX_LIMIT, MAX_WINDOW, HotScanner
from .chan.payload import (build_account_overlay, build_chart, build_table,
                           parse_account_ops_query, parse_insight_query,
                           parse_coverage_query, parse_query, parse_replay_query,
                           parse_score_query)
from .chan.rank import RankScanner
from .chan.replay_cache import ReplayCache

__all__ = [
    "ChanChartHandler",
    "ChanInsightHandler",
    "ChanTableHandler",
    "ChanDemoHandler",
    "ChanHotHandler",
    "ChanWatchlistHandler",
    "read_demo_html",
]


def _demo_candidates() -> Sequence[Path]:
    env = os.environ.get("CHAN_DEMO_PATH")
    here = Path(__file__).resolve()
    return [
        Path(env) if env else None,
        here.parent / "chan" / "static" / "chan_demo.html",
        here.parents[2] / "doc" / "chan" / "demo" / "chan_demo.html",
    ]


def read_demo_html(candidates: Optional[Sequence[Path]] = None) -> Tuple[str, Path]:
    """读取交付页 HTML；找不到抛 ``FileNotFoundError``。"""
    for path in (candidates if candidates is not None else _demo_candidates()):
        if path and path.is_file():
            return path.read_text(encoding="utf-8"), path
    raise FileNotFoundError("chan_demo.html 不存在")


class ChanDemoHandler(QABaseHandler):
    """只读交付页：返回缠论图表静态 HTML。"""

    async def get(self):
        try:
            html, _path = read_demo_html()
        except FileNotFoundError as exc:
            _json(self, 503, {"status": "unavailable", "error": str(exc)})
            return
        self.set_status(200)
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.write(html)


def _query(handler) -> dict:
    return {
        k: v[0].decode("utf-8") if isinstance(v[0], bytes) else str(v[0])
        for k, v in handler.request.arguments.items()
    }


def _json(handler, status: int, payload: dict) -> None:
    handler.set_status(status)
    handler.set_header("Content-Type", "application/json; charset=utf-8")
    handler.write(json.dumps(payload, ensure_ascii=False))


class _ChanBase(QABaseHandler):
    def _load(self, q: dict):
        """按 ``freq`` 读取：D 直读 / W·M 向上聚合 / 60m 读 stock_min。"""
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader

        loader = DailyBarLoader()
        try:
            latest = getattr(loader, "latest_complete_trade_date", None)
            if callable(latest):
                try:
                    complete = latest()
                except Exception:  # noqa: BLE001 - 读取失败不阻断，但保留原请求
                    complete = None
                if complete and q["end"] > complete:
                    q["end"] = complete
                    q["end_clamped"] = complete
            bars = loader.load_freq(
                q["code"],
                str(q["freq"]),
                q["start"],
                q["end"],
                market=q["symbol"][:2],
                adjust=str(q.get("adjust") or "qfq"),
            )
            q["source"] = dict(getattr(loader, "last_source", {}) or {})
            return bars
        finally:
            loader.close()

    def _handle(self, builder) -> None:
        from QUANTAXIS.QAFetch.chan.loader import DataUnavailable

        try:
            q = parse_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        try:
            bars = self._load(q)
        except DataUnavailable as exc:
            _json(self, 503, {"status": "unavailable", "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return

        try:
            payload = builder(bars, q)
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        _json(self, 200, payload)


class ChanChartHandler(_ChanBase):
    async def get(self):
        self._handle(build_chart)


class ChanTableHandler(_ChanBase):
    async def get(self):
        self._handle(build_table)


INSIGHT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-chan-insight")


class ChanInsightHandler(QABaseHandler):
    """事件、提醒、单股资金回测与 1/3/5/10/20 日概率（只读）。"""

    async def get(self):
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable
        from QUANTAXIS.QAStrategy.chan.insight import InsightUnavailable, build_insight

        try:
            q = parse_insight_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        def compute():
            loader = DailyBarLoader()
            try:
                bars = loader.load(
                    str(q["code"]), str(q["history_start"]), str(q["end"]),
                    market=str(q["symbol"])[:2],
                )
            finally:
                loader.close()
            return build_insight(
                bars, q, str(q["symbol"]), pooled=RANK_SCANNER.pooled()
            )

        try:
            payload = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(INSIGHT_EXECUTOR, compute),
                timeout=45,
            )
        except InsightUnavailable as exc:
            _json(self, 422, {"status": "unavailable", "error": str(exc)})
            return
        except DataUnavailable as exc:
            _json(self, 503, {"status": "unavailable", "error": str(exc)})
            return
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except asyncio.TimeoutError:
            _json(self, 503, {"status": "unavailable", "error": "缠论洞察计算超时，请缩小窗口或稍后重试"})
            return
        except Exception as exc:  # noqa: BLE001 - 对外只暴露类型
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return
        _json(self, 200, payload)




ACCOUNT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-chan-account")


class ChanAccountOpsHandler(QABaseHandler):
    """账户操作点（只读）：实盘/回测账户的买入、卖出与当前持仓成本。"""

    async def get(self):
        from pymongo.errors import PyMongoError

        from QUANTAXIS.QASU.chan.account_ops import load_account_overlay
        from QUANTAXIS.QASU.desk.market_repository import QueryError

        try:
            q = parse_account_ops_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        def compute():
            from QUANTAXIS.QAUtil.QASetting import QASETTING

            client = QASETTING.client
            raw = load_account_overlay(
                client.quantaxis, client.QAREALTIME,
                symbol=str(q["symbol"]), source=str(q["source"]),
                account=q.get("account"), start=q.get("start"), end=q.get("end"),
            )
            return build_account_overlay(raw)

        try:
            payload = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(ACCOUNT_EXECUTOR, compute),
                timeout=20,
            )
        except QueryError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except PyMongoError as exc:
            _json(self, 503, {"status": "unavailable", "error_type": type(exc).__name__})
            return
        except asyncio.TimeoutError:
            _json(self, 503, {"status": "unavailable", "error": "账户操作读取超时"})
            return
        except Exception as exc:  # noqa: BLE001 - 对外只暴露类型
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return
        _json(self, 200, payload)



class ChanScoreHandler(QABaseHandler):
    """单股质量分（V2.0）：最新买点的分数、等级、分项与硬性过滤。"""

    async def get(self):
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable
        from QUANTAXIS.QAIndicator.chan.params import ChanParams
        from QUANTAXIS.QAStrategy.chan.score_card import build_score_card

        try:
            q = parse_score_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        def compute():
            loader = DailyBarLoader()
            try:
                bars = loader.load(
                    str(q["code"]), str(q["history_start"]), str(q["end"]),
                    market=str(q["market"]),
                )
                try:
                    minute = loader.load_min(
                        str(q["code"]), str(q["start"]), str(q["end"]),
                        freq="60min", market=str(q["market"]),
                    )
                except DataUnavailable:
                    minute = None
            finally:
                loader.close()
            return build_score_card(
                bars, ChanParams(zs_basis=str(q["basis"])), minute, str(q["basis"])
            )

        try:
            payload = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(INSIGHT_EXECUTOR, compute),
                timeout=45,
            )
        except DataUnavailable as exc:
            _json(self, 503, {"status": "unavailable", "error": str(exc)})
            return
        except asyncio.TimeoutError:
            _json(self, 503, {"status": "unavailable", "error": "质量分计算超时"})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return
        _json(self, 200, payload)



class ChanCoverageHandler(QABaseHandler):
    """单标的行情覆盖（只读）：供「补齐数据」按钮在写库前展示现状。"""

    async def get(self):
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader

        try:
            q = parse_coverage_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        def compute():
            loader = DailyBarLoader()
            try:
                return loader.coverage(str(q["code"]), market=str(q["market"]))
            finally:
                loader.close()

        try:
            payload = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(INSIGHT_EXECUTOR, compute),
                timeout=20,
            )
        except asyncio.TimeoutError:
            _json(self, 503, {"status": "unavailable", "error": "覆盖查询超时"})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return
        _json(self, 200, {"status": "available", **payload})

HOT_SCANNER = HotScanner()
HOT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-chan-hot")
WATCHLIST_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-chan-watch")
REPLAY_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-chan-replay")
REPLAY_CACHE = ReplayCache()


class ChanReplayHandler(QABaseHandler):
    """R1：逐根回放紧凑快照（每步按 as_of 截断重算，PIT）。

    R4：结果按 ``symbol+window+end+history_start+basis+params_hash`` 缓存 15 分钟；
    并发同键只算一次，等待超时返回 ``warming``（202），不返回空表。
    """

    async def get(self):
        from QUANTAXIS.QAFetch.chan.loader import DailyBarLoader, DataUnavailable
        from QUANTAXIS.QAIndicator.chan.params import ChanParams
        from QUANTAXIS.QAStrategy.chan.insight import InsightUnavailable
        from QUANTAXIS.QAStrategy.chan.replay import build_replay

        try:
            q = parse_replay_query(_query(self))
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return

        key = (
            str(q["symbol"]),
            int(q["window"]),
            str(q["end"]),
            str(q["history_start"]),
            str(q["basis"]),
            ChanParams(zs_basis=str(q["basis"])).params_hash(),
        )

        def compute():
            loader = DailyBarLoader()
            try:
                bars = loader.load(
                    str(q["code"]), str(q["history_start"]), str(q["end"]),
                    market=str(q["symbol"])[:2],
                )
            finally:
                loader.close()
            return build_replay(bars, q, str(q["symbol"]), window=int(q["window"]))

        try:
            payload, cache_state = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    REPLAY_EXECUTOR, lambda: REPLAY_CACHE.get(key, compute)
                ),
                timeout=60,
            )
        except InsightUnavailable as exc:
            _json(self, 422, {"status": "unavailable", "error": str(exc)})
            return
        except DataUnavailable as exc:
            _json(self, 503, {"status": "unavailable", "error": str(exc)})
            return
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except asyncio.TimeoutError:
            payload = REPLAY_CACHE.warming_payload()
            _json(self, 202, payload)
            return
        except Exception as exc:  # noqa: BLE001 - 对外只暴露类型
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return

        if payload is None:
            _json(self, 202, REPLAY_CACHE.warming_payload())
            return
        payload = {**payload, "meta": {**payload["meta"], "cache": cache_state}}
        _json(self, 200, payload)



class ChanHotHandler(QABaseHandler):
    """最近出现买点的标的排行（服务端解析股票池，不接受客户端代码列表）。"""

    async def get(self):
        try:
            limit = _bounded_int(self.get_argument("limit", str(DEFAULT_LIMIT)), 1, MAX_LIMIT, "limit")
            window = _bounded_int(self.get_argument("window", str(DEFAULT_WINDOW)), 1, MAX_WINDOW, "window")
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        basis = (self.get_argument("basis", "bi") or "bi").strip()
        if basis not in ("bi", "xd"):
            _json(self, 400, {"status": "error", "error": "basis 非法，可选：('xd', 'bi')"})
            return
        loop = asyncio.get_running_loop()
        try:
            payload, cache_state = await asyncio.wait_for(
                loop.run_in_executor(HOT_EXECUTOR, lambda: HOT_SCANNER.get(limit, window, basis)),
                timeout=25,
            )
        except asyncio.TimeoutError:
            payload = HOT_SCANNER.warming_payload(limit, window, basis)
            cache_state = "warming"
            _json(self, 202, {**payload, "meta": {**payload["meta"], "cache": cache_state}})
            return
        except Exception as exc:  # noqa: BLE001 - 对外只暴露类型
            _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
            return
        payload = {**payload, "meta": {**payload["meta"], "cache": cache_state}}
        # warming 是"首次计算尚未完成"的中间态，不是失败：用 202 表达已受理，
        # 让前端展示"计算中"而不是错误（503 仅用于真正失败的扫描）。
        if payload["status"] == "warming":
            _json(self, 202, payload)
            return
        status = 200 if payload["status"] in ("available", "degraded") else 503
        _json(self, status, payload)


class ChanWatchlistHandler(QABaseHandler):
    """自选关注：单文档 upsert / delete，仅用户点击触发。"""

    def _repo(self):
        from QUANTAXIS.QASU.chan.watchlist import WatchlistRepository
        from QUANTAXIS.QAUtil.QASetting import QASETTING

        return WatchlistRepository(QASETTING.client.quantaxis)

    def _run(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(
            WATCHLIST_EXECUTOR, lambda: fn(*args)
        )

    async def get(self):
        from QUANTAXIS.QASU.chan.watchlist import WatchlistError

        try:
            items = await self._run(self._repo().list)
        except WatchlistError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "unavailable", "error_type": type(exc).__name__})
            return
        _json(self, 200, {"status": "available", "count": len(items), "items": items})

    async def post(self):
        from QUANTAXIS.QASU.chan.watchlist import WatchlistError

        try:
            body = json.loads(self.request.body.decode("utf-8") or "{}")
        except ValueError:
            _json(self, 400, {"status": "error", "error": "请求体需为 JSON"})
            return
        if not isinstance(body, dict):
            _json(self, 400, {"status": "error", "error": "请求体需为 JSON 对象"})
            return
        try:
            doc = await self._run(
                self._repo().add,
                str(body.get("security_id", "")),
                str(body.get("name", "")),
                str(body.get("note", "")),
            )
        except WatchlistError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "unavailable", "error_type": type(exc).__name__})
            return
        _json(self, 200, {"status": "available", "item": doc})

    async def delete(self):
        from QUANTAXIS.QASU.chan.watchlist import WatchlistError

        security_id = self.get_argument("security_id", "")
        try:
            removed = await self._run(self._repo().remove, security_id)
        except WatchlistError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            _json(self, 503, {"status": "unavailable", "error_type": type(exc).__name__})
            return
        _json(self, 200, {"status": "available", "removed": removed})


def _bounded_int(raw: str, low: int, high: int, name: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 需为整数") from exc
    if not low <= value <= high:
        raise ValueError(f"{name} 需在 {low}~{high}")
    return value





RANK_SCANNER = RankScanner()
RANK_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-chan-rank")


class ChanRankHandler(QABaseHandler):
    """M5：全市场缠论信号榜（只读；概率降序；warming/缓存）。"""

    async def get(self):
        from .chan.rank import MAX_HORIZON, MAX_LIMIT
        from QUANTAXIS.QAStrategy.chan.board import DEFAULT_BUY_MIN, DEFAULT_WATCH_MIN

        try:
            horizon = _bounded_int(self.get_argument("horizon", "5"), 1, MAX_HORIZON, "horizon")
            window = _bounded_int(self.get_argument("window", "10"), 1, 60, "window")
            limit = _bounded_int(self.get_argument("limit", "10"), 1, MAX_LIMIT, "limit")
            offset = _bounded_int(self.get_argument("offset", "0"), 0, 1000, "offset")
            raw_universe = self.get_argument("universe_limit", "")
            universe_limit = int(raw_universe) if raw_universe else None
            if universe_limit is not None and universe_limit < 10:
                raise ValueError("universe_limit 需 >= 10")
            board = (self.get_argument("board", "all") or "all").strip()
            if board not in ("all", "buy", "watch"):
                raise ValueError("board 非法，可选：('all','buy','watch')")
            buy_min = float(self.get_argument("buy_min", str(DEFAULT_BUY_MIN)))
            watch_min = float(self.get_argument("watch_min", str(DEFAULT_WATCH_MIN)))
            if not (0 <= watch_min < buy_min <= 100):
                raise ValueError("需满足 0 <= watch_min < buy_min <= 100")
        except ValueError as exc:
            _json(self, 400, {"status": "error", "error": str(exc)})
            return
        basis = (self.get_argument("basis", "bi") or "bi").strip()
        if basis not in ("bi", "xd"):
            _json(self, 400, {"status": "error", "error": "basis 非法，可选：('xd', 'bi')"})
            return

        loop = asyncio.get_running_loop()
        # 快路径：内存/落盘缓存直接返回，不占扫描 worker
        payload, cache_state = RANK_SCANNER.peek(
            horizon, window, basis, universe_limit
        )
        if payload is None:
            try:
                payload, cache_state = await asyncio.wait_for(
                    loop.run_in_executor(
                        RANK_EXECUTOR,
                        lambda: RANK_SCANNER.get(horizon, window, basis, universe_limit,
                                                 limit, offset, buy_min, watch_min),
                    ),
                    timeout=20,
                )
            except asyncio.TimeoutError:
                payload, cache_state = None, "warming"
            except Exception as exc:  # noqa: BLE001
                _json(self, 503, {"status": "failed", "error_type": type(exc).__name__})
                return

        if payload is None:
            _json(self, 202, {**RANK_SCANNER.warming_payload(), "meta": {
                **RANK_SCANNER.warming_payload()["meta"], "cache": "warming"}})
            return
        all_items = payload.get("items", [])
        if board != "all":
            all_items = [item for item in all_items if item.get("board") == board]
        items = all_items[offset: offset + limit]
        body = {**payload, "items": items,
                "meta": {**payload["meta"], "cache": cache_state,
                         "board": board, "offset": offset, "limit": limit}}
        _json(self, 200 if payload["status"] in ("available", "degraded") else 503, body)
