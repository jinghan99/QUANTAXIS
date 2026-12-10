"""真实行情读取（只读）。

职责边界（AGENTS.md 第 4.1 节）：本模块只负责**读取与就绪检查**，
不做结构计算、不落库、不写数据库。

数据源
------
MongoDB ``quantaxis.stock_day``（原始日线，2020-01-02 起）。

已知限制
--------
- ``stock_day_qfq`` 目前只有一个 2026 年快照，无法覆盖长历史，
  因此结构计算暂用原始价，调用方需在报告中标注 ``adj_mode=raw``。
- 查询必须带 ``hint(market_1_code_1_date_1)``，否则会走全表扫描。
"""
from __future__ import annotations

import pathlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from ...QAIndicator.chan.bars import RawBar

__all__ = [
    "DataUnavailable",
    "DailyBarLoader",
    "market_of",
    "SUPPORTED_MIN_FREQS",
    "RESAMPLE_FREQS",
    "MIN_FREQ_ALIASES",
    "SHANGHAI",
    "MIN_BAR_DATETIME_FORMAT",
]

#: 交易日/bar 结束时间统一按 Asia/Shanghai 判断（与 ``QAFetch.tdx_daily`` 一致）。
SHANGHAI = ZoneInfo("Asia/Shanghai")
#: ``stock_min.datetime`` 的存储格式，也是区间比较依据。
MIN_BAR_DATETIME_FORMAT = "%Y-%m-%d %H:%M"

#: ``stock_min.type`` 使用的分钟周期前缀（实际是否存在由数据决定，不预先断言）。
SUPPORTED_MIN_FREQS = ("1min", "5min", "15min", "30min", "60min")
#: 由日线向上聚合得到的频率。
RESAMPLE_FREQS = ("W", "M")
#: 接口/前端频率别名 → ``stock_min.type``。
MIN_FREQ_ALIASES = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "60m": "60min",
}


#: 兼容旧的导入路径；真实解析统一走 :mod:`QUANTAXIS.QASetting.mongo`。
DEFAULT_CONFIG = pathlib.Path.home() / ".local/share/quantaxis-local/database.json"


def _next_day(end: str) -> str:
    """``YYYY-MM-DD`` → 次日 ``YYYY-MM-DD``，作为 ``datetime`` 字符串的互斥上界。"""
    return (datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")


class DataUnavailable(RuntimeError):
    """数据缺失或不可用（不得用空列表冒充正常结果）。"""


def market_of(code: str) -> str:
    """按 A 股代码前缀推断市场。"""
    if code.startswith(("6", "9")):
        return "SH"
    if code.startswith(("0", "2", "3")):
        return "SZ"
    if code.startswith(("4", "8")):
        return "BJ"
    raise ValueError(f"无法推断市场：{code}")


@dataclass
class DailyBarLoader:
    """只读日线加载器。

    ``adjust`` 支持两种口径：

    - ``raw``：``stock_day`` 原始价（默认，结构算法与历史口径不变）；
    - ``qfq``：``stock_day_qfq`` 的规范快照（``environment`` 下 ``status=completed``），
      用于把缠论结构叠加到前复权 K 线上；快照未覆盖请求窗口时在 ``last_source``
      中标记 ``coverage=partial``，不静默用原始价替代。
    """

    uri: Optional[str] = None
    database: str = "quantaxis"
    timeout_ms: int = 20_000
    collection: object | None = None  # 测试注入用
    qfq_collection: object | None = None  # 测试注入用
    canonical_collection: object | None = None  # 测试注入用
    environment: str = "dev"

    def __post_init__(self) -> None:
        self._client = None
        self.min_collection = None
        #: 解析到的配置来源（argument/MONGODB_URI/配置文件），用于诊断日志。
        self.config_source = 'injected' if self.collection is not None else ''
        #: 最近一次读取的口径/覆盖信息，供 HTTP 层写入 meta；只描述已读数据。
        self.last_source: Dict[str, object] = {}
        if self.collection is None:
            if self.uri is None:
                # 启动器已校验并把最终配置写入 MONGODB_URI；这里统一按同一优先级解析，
                # 不再假设 HOME 下一定存在 database.json（FPK 运行时 HOME 与配置目录不同）。
                from QUANTAXIS.QASetting.mongo import resolve_mongo_config

                resolved = resolve_mongo_config()
                self.uri = resolved.uri
                self.database = resolved.database or self.database
                self.config_source = resolved.source
            from pymongo import MongoClient

            self._client = MongoClient(self.uri, serverSelectionTimeoutMS=5_000)
            db = self._client[self.database]
            self.collection = db["stock_day"]
            self.min_collection = db["stock_min"]
            self.qfq_collection = db["stock_day_qfq"]
            self.canonical_collection = db["stock_day_qfq_canonical"]

    # ------------------------------------------------------------------
    def load(
        self,
        code: str,
        start: str,
        end: str,
        market: str | None = None,
        adjust: str = "raw",
    ) -> List[RawBar]:
        adjust = (adjust or "raw").strip().lower()
        if adjust not in ("raw", "qfq"):
            raise ValueError("adjust 仅支持 raw/qfq")
        if adjust == "qfq":
            return self._load_qfq(code, start, end, market)
        market = market or market_of(code)
        cursor = (
            self.collection.find(
                {"market": market, "code": code, "date": {"$gte": start, "$lte": end}},
                {
                    "_id": 0,
                    "date": 1,
                    "open": 1,
                    "high": 1,
                    "low": 1,
                    "close": 1,
                    "vol": 1,
                    "amount": 1,
                },
            )
            .hint("market_1_code_1_date_1")
            .sort("date", 1)
            .max_time_ms(self.timeout_ms)
        )
        docs = list(cursor)
        if not docs:
            raise DataUnavailable(
                f"{market}{code} 在 {start}~{end} 无数据（stock_day 覆盖 2020 起）"
            )
        bars = self._to_bars(code, market, docs)
        self.last_source = {
            "adjustment": "raw",
            "snapshot_id": None,
            "coverage": "raw",
            "first_date": bars[0].dt.date().isoformat(),
            "last_date": bars[-1].dt.date().isoformat(),
            "requested_start": start,
            "requested_end": end,
        }
        return bars

    def _load_qfq(
        self, code: str, start: str, end: str, market: str | None = None
    ) -> List[RawBar]:
        """读取规范前复权快照（``stock_day_qfq``）。

        规范快照由 ``stock_day_qfq_canonical`` 元数据指向；查询必须带
        ``snapshot_id+market+code+date`` 索引，不能用无界 ``count_documents``
        （实测会超时）。快照未覆盖请求窗口时返回已覆盖部分并显式标记
        ``coverage=partial``，绝不回退到原始价。
        """
        if self.qfq_collection is None or self.canonical_collection is None:
            raise DataUnavailable("前复权集合未初始化")
        market = market or market_of(code)
        snapshot = self.canonical_collection.find_one(
            {
                "environment": self.environment,
                "security_id": f"{market}:{code}",
                "status": "completed",
            },
            {
                "_id": 0,
                "snapshot_id": 1,
                "first_date": 1,
                "last_date": 1,
                "row_count": 1,
            },
        )
        if not snapshot or not snapshot.get("snapshot_id"):
            raise DataUnavailable(
                f"{market}{code} 无已完成的前复权规范快照（adjust=qfq 不可用）"
            )
        snapshot_id = str(snapshot["snapshot_id"])
        cursor = (
            self.qfq_collection.find(
                {
                    "snapshot_id": snapshot_id,
                    "market": market,
                    "code": code,
                    "date": {"$gte": start, "$lte": end},
                },
                {
                    "_id": 0,
                    "date": 1,
                    "open": 1,
                    "high": 1,
                    "low": 1,
                    "close": 1,
                    "vol": 1,
                    "amount": 1,
                },
            )
            .hint("snapshot_id_1_market_1_code_1_date_1")
            .sort("date", 1)
            .max_time_ms(self.timeout_ms)
        )
        docs = list(cursor)
        if not docs:
            raise DataUnavailable(
                f"{market}{code} 前复权快照在 {start}~{end} 无数据"
                f"（快照 {snapshot.get('first_date')}~{snapshot.get('last_date')}）"
            )
        bars = self._to_bars(code, market, docs)
        covered_start = str(snapshot.get("first_date") or bars[0].dt.date().isoformat())
        covered_end = str(snapshot.get("last_date") or bars[-1].dt.date().isoformat())
        coverage = "full" if covered_start <= start and covered_end >= end else "partial"
        self.last_source = {
            "adjustment": "qfq",
            "snapshot_id": snapshot_id,
            "coverage": coverage,
            "first_date": covered_start,
            "last_date": covered_end,
            "requested_start": start,
            "requested_end": end,
            "row_count": snapshot.get("row_count"),
        }
        return bars

    def load_min(
        self,
        code: str,
        start: str,
        end: str,
        freq: str = "60min",
        market: str | None = None,
        now: Optional[datetime] = None,
    ) -> List[RawBar]:
        """读取分钟/小时线（``stock_min``，``type`` 字段区分周期）。

        时间上界必须用「``end`` 次日 0 点」的互斥上界：``stock_min.datetime``
        存的是 ``YYYY-MM-DD HH:MM`` 字符串，直接写 ``$lte: end``（``YYYY-MM-DD``）
        会把 ``end`` 当天的全部 bar 判为“晚于上界”而丢弃
        （``"2026-11-12 10:30" <= "2026-11-12"`` 为 False），表现为采集成功但
        当天 60 分钟 K 线不展示。

        周期未走完的 bar（``datetime`` 晚于 ``now``）不返回，避免把仍在形成的
        bar 当作完整收盘 bar 参与结构计算。
        """
        if self.min_collection is None:
            raise DataUnavailable("min_collection 未初始化")
        market = market or market_of(code)
        current = now or datetime.now(SHANGHAI)
        if current.tzinfo is None:
            current = current.replace(tzinfo=SHANGHAI)
        cursor = (
            self.min_collection.find(
                {
                    "market": market,
                    "code": code,
                    "type": freq,
                    "datetime": {"$gte": start, "$lt": _next_day(end)},
                },
                {
                    "_id": 0,
                    "datetime": 1,
                    "open": 1,
                    "high": 1,
                    "low": 1,
                    "close": 1,
                    "vol": 1,
                    "amount": 1,
                },
            )
            # 实测 ``market_code_type_datetime`` 才是覆盖查询（另一索引慢 4~7s）
            .hint("market_code_type_datetime")
            .sort("datetime", 1)
            .max_time_ms(self.timeout_ms)
        )
        docs = [
            d
            for d in cursor
            if datetime.strptime(d["datetime"], MIN_BAR_DATETIME_FORMAT).replace(
                tzinfo=SHANGHAI
            )
            <= current
        ]
        if not docs:
            raise DataUnavailable(f"{market}{code} {freq} 在 {start}~{end} 无已完成数据")
        bars = self._to_min_bars(code, market, docs, freq)
        self.last_source = {
            "adjustment": "raw",
            "snapshot_id": None,
            "coverage": "raw",
            "first_date": bars[0].dt.date().isoformat(),
            "last_date": bars[-1].dt.date().isoformat(),
            "requested_start": start,
            "requested_end": end,
        }
        return bars

    def coverage(self, code: str, market: Optional[str] = None) -> Dict[str, object]:
        """单标的行情覆盖（只读）：日线与 60 分钟的最早/最晚/根数。"""
        market = market or market_of(code)
        symbol = f"{market}{code}"
        daily = self.collection
        day_query = {"market": market, "code": code}
        day_first = daily.find_one(day_query, {"_id": 0, "date": 1},
                                   sort=[("date", 1)], max_time_ms=self.timeout_ms)
        day_last = daily.find_one(day_query, {"_id": 0, "date": 1},
                                  sort=[("date", -1)], max_time_ms=self.timeout_ms)
        day_count = daily.count_documents(day_query, maxTimeMS=self.timeout_ms)
        minute = {}
        if self.min_collection is not None:
            min_query = {"market": market, "code": code, "type": "60min"}
            first = self.min_collection.find_one(
                min_query, {"_id": 0, "datetime": 1},
                sort=[("datetime", 1)], max_time_ms=self.timeout_ms)
            last = self.min_collection.find_one(
                min_query, {"_id": 0, "datetime": 1},
                sort=[("datetime", -1)], max_time_ms=self.timeout_ms)
            minute = {
                "first": (first or {}).get("datetime"),
                "last": (last or {}).get("datetime"),
                "count": self.min_collection.count_documents(
                    min_query, maxTimeMS=self.timeout_ms),
            }
        return {
            "symbol": symbol,
            "market": market,
            "code": code,
            "daily": {
                "first": (day_first or {}).get("date"),
                "last": (day_last or {}).get("date"),
                "count": day_count,
            },
            "minute60": minute,
        }

    def load_min_batch(
        self,
        pairs: Iterable[Tuple[str, str]],
        start: str,
        end: str,
        freq: str = "60min",
        now: Optional[datetime] = None,
        chunk: int = 200,
    ) -> Dict[str, List[RawBar]]:
        """批量读取分钟线（按市场分组 + ``$in`` 代码，走复合索引）。

        返回 ``{symbol: bars}``；**没有数据的标的不会出现在结果里**，
        调用方据此判定"该标的的 60 分钟口径是否可用"，而不是预设缺失。
        """
        if self.min_collection is None:
            raise DataUnavailable("min_collection 未初始化")
        current = now or datetime.now(SHANGHAI)
        if current.tzinfo is None:
            current = current.replace(tzinfo=SHANGHAI)
        self.last_minute_failures: List[str] = []
        by_market: Dict[str, List[str]] = {}
        for market, code in pairs:
            by_market.setdefault(market, []).append(code)
        out: Dict[str, List[RawBar]] = {}
        for market, codes in by_market.items():
            for index in range(0, len(codes), chunk):
                part = codes[index:index + chunk]
                grouped: Dict[str, List[dict]] = {}
                try:
                    cursor = (
                        self.min_collection.find(
                            {
                                "market": market,
                                "code": {"$in": part},
                                "type": freq,
                                "datetime": {"$gte": start, "$lt": _next_day(end)},
                            },
                            {
                                "_id": 0, "code": 1, "datetime": 1, "open": 1, "high": 1,
                                "low": 1, "close": 1, "vol": 1, "amount": 1,
                            },
                        )
                        .hint("market_code_type_datetime")
                        .sort([("code", 1), ("datetime", 1)])
                        .max_time_ms(max(self.timeout_ms, 20000))
                    )
                    for doc in cursor:
                        stamp = datetime.strptime(
                            doc["datetime"], MIN_BAR_DATETIME_FORMAT
                        ).replace(tzinfo=SHANGHAI)
                        if stamp > current:
                            continue
                        grouped.setdefault(str(doc["code"]), []).append(doc)
                except Exception as exc:  # noqa: BLE001 - 单块失败不丢其它块
                    self.last_minute_failures.append(
                        f"{market}@{index}:{type(exc).__name__}"
                    )
                    # 对半重试一次，尽量保住部分标的
                    half = max(1, len(part) // 2)
                    for sub in (part[:half], part[half:]):
                        if not sub:
                            continue
                        try:
                            docs = list(
                                self.min_collection.find(
                                    {
                                        "market": market,
                                        "code": {"$in": sub},
                                        "type": freq,
                                        "datetime": {"$gte": start, "$lt": _next_day(end)},
                                    },
                                    {"_id": 0, "code": 1, "datetime": 1, "open": 1,
                                     "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1},
                                )
                                .hint("market_code_type_datetime")
                                .sort([("code", 1), ("datetime", 1)])
                                .max_time_ms(max(self.timeout_ms, 20000))
                            )
                        except Exception as exc2:  # noqa: BLE001
                            self.last_minute_failures.append(
                                f"{market}@{index}/sub:{type(exc2).__name__}"
                            )
                            continue
                        for doc in docs:
                            stamp = datetime.strptime(
                                doc["datetime"], MIN_BAR_DATETIME_FORMAT
                            ).replace(tzinfo=SHANGHAI)
                            if stamp > current:
                                continue
                            grouped.setdefault(str(doc["code"]), []).append(doc)
                for code, docs in grouped.items():
                    out[f"{market}{code}"] = self._to_min_bars(code, market, docs, freq)
        return out

    @staticmethod
    def _to_min_bars(code: str, market: str, docs: List[dict], freq: str) -> List[RawBar]:
        bars: List[RawBar] = []
        for i, d in enumerate(docs):
            bars.append(
                RawBar(
                    symbol=f"{market}{code}",
                    dt=datetime.strptime(d["datetime"], MIN_BAR_DATETIME_FORMAT),
                    open=float(d["open"]),
                    high=float(d["high"]),
                    low=float(d["low"]),
                    close=float(d["close"]),
                    vol=float(d.get("vol") or 0.0),
                    amount=float(d.get("amount") or 0.0),
                    freq=freq,
                    idx=i,
                )
            )
        return bars

    def load_freq(
        self,
        code: str,
        freq: str,
        start: str,
        end: str,
        market: str | None = None,
        now: Optional[datetime] = None,
        adjust: str = "raw",
    ) -> List[RawBar]:
        """按频率读取：D 直读，W/M 由日线向上聚合，60m 读 ``stock_min``。

        ``adjust=qfq`` 仅支持日线及由日线聚合的 W/M；分钟线没有前复权口径，
        显式抛 :class:`DataUnavailable`，不把原始价冒充前复权。
        """
        if freq == "D":
            return self.load(code, start, end, market=market, adjust=adjust)
        if freq in RESAMPLE_FREQS:
            from ...QAData.chan.resample import resample_monthly, resample_weekly

            daily = self.load(code, start, end, market=market, adjust=adjust)
            return resample_weekly(daily) if freq == "W" else resample_monthly(daily)
        if freq in MIN_FREQ_ALIASES:
            if (adjust or "raw").strip().lower() == "qfq":
                raise DataUnavailable(
                    f"{freq} 无前复权口径（stock_min 为原始价）；请使用日/周/月线"
                )
            resolved = MIN_FREQ_ALIASES[freq]
            try:
                return self.load_min(
                    code, start, end, freq=resolved, market=market, now=now
                )
            except DataUnavailable as exc:
                raise DataUnavailable(
                    f"{exc}；该周期是否已采集取决于 stock_min.type={resolved}"
                ) from exc
        raise DataUnavailable(
            f"freq={freq} 不支持：可选 D/{'/'.join(RESAMPLE_FREQS)}/"
            f"{'/'.join(MIN_FREQ_ALIASES)}"
        )

    def latest_trade_date(self) -> str:
        """``stock_day`` 最新交易日（YYYY-MM-DD），走 ``date_1`` 索引。"""
        doc = self.collection.find_one({}, {"_id": 0, "date": 1}, sort=[("date", -1)])
        if not doc or not doc.get("date"):
            raise DataUnavailable("stock_day 无数据")
        return str(doc["date"])

    def latest_complete_trade_date(
        self,
        min_coverage: float = 0.95,
        lookback_days: int = 5,
    ) -> str:
        """最后一个**采集完整**的交易日。

        采集当日往往只有少量文档（正在写入），若直接用最大 ``date`` 做股票池，
        榜单会退化成 1~2 只标的。判定口径：当日行数 ≥ ``min_coverage`` ×
        前一交易日行数；不满足则向前回退，最多回退 ``lookback_days`` 个交易日。

        找不到完整交易日时抛 :class:`DataUnavailable`，不返回残缺日期。
        """
        if not (0.0 < min_coverage <= 1.0):
            raise ValueError("min_coverage 必须在 (0, 1] 内")
        if lookback_days < 1:
            raise ValueError("lookback_days 必须 >= 1")

        dates: List[str] = []
        probe = self.collection.find_one(
            {}, {"_id": 0, "date": 1}, sort=[("date", -1)]
        )
        if not probe or not probe.get("date"):
            raise DataUnavailable("stock_day 无数据")
        dates.append(str(probe["date"]))
        # 逐日回退：每次只取“严格早于上一候选日”的最新一天。
        # 不能用 ``find().limit(N)`` 收集日期——单日文档数可能远大于 N，
        # 会把候选集压成一天，导致残缺日被当成唯一候选。
        for _ in range(lookback_days):
            previous = self.collection.find_one(
                {"date": {"$lt": dates[-1]}},
                {"_id": 0, "date": 1},
                sort=[("date", -1)],
            )
            if not previous or not previous.get("date"):
                break
            dates.append(str(previous["date"]))

        counts: List[Tuple[str, int]] = []
        for day in dates:
            try:
                counts.append((day, int(self.collection.count_documents(
                    {"date": day}, hint="date_1", maxTimeMS=self.timeout_ms
                ))))
            except TypeError:
                # 测试桩或旧驱动不支持 kwargs
                counts.append((day, int(self.collection.count_documents({"date": day}))))

        for index, (day, rows) in enumerate(counts):
            if rows <= 0:
                continue
            if index + 1 >= len(counts):
                # 最老的一天没有更早参照：只在它是唯一候选时才接受，
                # 否则宁可显式失败，也不把残缺日当完整日（A1）。
                if len(counts) == 1:
                    return day
                break
            previous = counts[index + 1][1]
            if previous <= 0 or rows >= min_coverage * previous:
                return day
        raise DataUnavailable(
            f"最近 {len(counts)} 个交易日都不完整（min_coverage={min_coverage}）"
        )

    def top_by_turnover(
        self,
        days: int = 20,
        limit: int = 120,
        name_filter: bool = True,
        require_complete: bool = True,
    ) -> List[dict]:
        """成交额排行（服务端解析股票池的唯一入口）。

        两步查询，避免全库聚合：

        1. 取最新交易日全市场成交额（单日查询，走 ``date_1`` 索引）；
        2. 只对候选（``limit * 2``）补 ``days`` 日历史，计算日均成交额并剔除
           停牌/新上市（bar 数不足）。

        ``require_complete=True`` 时使用「最后一个采集完整的交易日」；否则沿用
        最大 ``date``（当日采集未完成时会退化成 1~2 只标的）。

        返回 ``security_id`` / ``name`` / ``avg_amount`` / ``last_close`` / ``last_date``。
        """
        from datetime import date as _date
        from datetime import timedelta

        latest = (
            self.latest_complete_trade_date()
            if require_complete
            else self.latest_trade_date()
        )
        projection = {"_id": 0, "market": 1, "code": 1, "amount": 1, "close": 1}
        today = list(
            self.collection.find({"date": latest}, projection)
            .hint("date_1")
            .max_time_ms(self.timeout_ms)
        )
        if not today:
            raise DataUnavailable(f"{latest} 无行情")
        today.sort(key=lambda r: float(r.get("amount") or 0.0), reverse=True)
        candidates = today[: max(int(limit) * 2, 60)]
        codes = [r["code"] for r in candidates]
        markets = sorted({r["market"] for r in candidates})
        start = (_date.fromisoformat(latest) - timedelta(days=int(days) * 2 + 10)).isoformat()
        hist = self.collection.find(
            {
                "market": {"$in": markets},
                "code": {"$in": codes},
                "date": {"$gte": start, "$lte": latest},
            },
            {"_id": 0, "code": 1, "amount": 1},
        ).max_time_ms(self.timeout_ms)
        acc: Dict[str, List[float]] = {}
        for doc in hist:
            acc.setdefault(doc["code"], []).append(float(doc.get("amount") or 0.0))

        names: Dict[str, str] = {}
        if name_filter:
            for doc in self.collection.database["stock_list"].find(
                {"code": {"$in": codes}}, {"_id": 0, "code": 1, "name": 1}
            ):
                names[doc["code"]] = doc.get("name") or ""

        rows: List[dict] = []
        for row in candidates:
            code = row["code"]
            series = acc.get(code, [])
            if len(series) < days:
                continue
            name = names.get(code, "")
            if name_filter and ("ST" in name.upper() or "退" in name):
                continue
            rows.append(
                {
                    "security_id": f"{row['market']}{code}",
                    "code": code,
                    "market": row["market"],
                    "name": name,
                    "avg_amount": round(sum(series) / len(series), 2),
                    "last_close": float(row.get("close") or 0.0),
                    "last_date": latest,
                    "bars": len(series),
                }
            )
        rows.sort(key=lambda r: r["avg_amount"], reverse=True)
        return rows[: int(limit)]

    def load_batch(
        self, symbols: Iterable[tuple[str, str]], start: str, end: str,
        adjust: str = "raw",
    ) -> Dict[str, List[RawBar]]:
        """一次查询批量读取多只标的日线（信号榜这类全池扫描专用）。

        逐标的 ``find`` 在远端库上是 0.1~0.4s/次的往返成本，120 只即 15s+；
        这里合并为单次查询后按 ``market+code`` 分组，缺失标的自然不在结果里。
        """
        pairs = [(m, c) for m, c in symbols]
        if not pairs:
            return {}
        markets = sorted({m for m, _ in pairs})
        codes = sorted({c for _, c in pairs})
        adjust = (adjust or "raw").strip().lower()
        if adjust == "qfq":
            if self.qfq_collection is None or self.canonical_collection is None:
                raise DataUnavailable("前复权集合未初始化")
            snapshot = self.canonical_collection.find_one(
                {"environment": self.environment, "status": "completed"},
                {"_id": 0, "snapshot_id": 1})
            if not snapshot or not snapshot.get("snapshot_id"):
                raise DataUnavailable("缺少 canonical QFQ 快照")
            cursor = (
                self.qfq_collection.find(
                    {"snapshot_id": str(snapshot["snapshot_id"]),
                     "market": {"$in": markets},
                     "code": {"$in": codes},
                     "date": {"$gte": start, "$lte": end}},
                    {"_id": 0, "market": 1, "code": 1, "date": 1, "open": 1,
                     "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1},
                    batch_size=2000,
                )
                .hint("snapshot_id_1_market_1_code_1_date_1")
                .max_time_ms(max(self.timeout_ms, 30_000))
            )
        elif adjust == "raw":
            cursor = (
                self.collection.find(
                    {"market": {"$in": markets}, "code": {"$in": codes},
                     "date": {"$gte": start, "$lte": end}},
                    {"_id": 0, "market": 1, "code": 1, "date": 1, "open": 1,
                     "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1},
                    batch_size=2000,
                )
                .hint("market_1_code_1_date_1")
                .max_time_ms(max(self.timeout_ms, 30_000))
            )
        else:
            raise ValueError("adjust 仅支持 raw/qfq")
        grouped: Dict[str, List[dict]] = {}
        for doc in cursor:
            grouped.setdefault(f"{doc['market']}{doc['code']}", []).append(doc)
        out: Dict[str, List[RawBar]] = {}
        for symbol, docs in grouped.items():
            docs.sort(key=lambda d: d["date"])
            out[symbol] = self._to_bars(symbol[2:], symbol[:2], docs)
        return out

    def load_many(
        self, codes: Iterable[str], start: str, end: str
    ) -> Dict[str, List[RawBar]]:
        out: Dict[str, List[RawBar]] = {}
        errors: List[str] = []
        for code in codes:
            try:
                out[code] = self.load(code, start, end)
            except DataUnavailable as exc:
                errors.append(str(exc))
        if not out:
            raise DataUnavailable("; ".join(errors) or "无可用数据")
        return out

    # ------------------------------------------------------------------
    @staticmethod
    def _to_bars(code: str, market: str, docs: List[dict]) -> List[RawBar]:
        bars: List[RawBar] = []
        for i, d in enumerate(docs):
            bars.append(
                RawBar(
                    symbol=f"{market}{code}",
                    dt=datetime.strptime(d["date"], "%Y-%m-%d"),
                    open=float(d["open"]),
                    high=float(d["high"]),
                    low=float(d["low"]),
                    close=float(d["close"]),
                    vol=float(d.get("vol") or 0.0),
                    amount=float(d.get("amount") or 0.0),
                    freq="D",
                    idx=i,
                )
            )
        return bars

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def names_for(self, codes: Sequence[str]) -> Dict[str, str]:
        """批量取证券名称（``stock_list``）；缺失返回空字符串，不编造。"""
        wanted = [c for c in dict.fromkeys(codes) if c]
        out: Dict[str, str] = {}
        if not wanted:
            return out
        try:
            for doc in self.collection.database["stock_list"].find(
                {"code": {"$in": wanted}}, {"_id": 0, "code": 1, "name": 1}
            ):
                out[str(doc["code"])] = str(doc.get("name") or "")
        except Exception:  # noqa: BLE001 - 名称是展示字段，缺失不应中断扫描
            return out
        return out

    def symbols_on(self, trade_date: str, limit: Optional[int] = None) -> List[dict]:
        """指定交易日的全部标的（按成交额降序，服务端解析股票池用）。

        走 ``date_1`` 索引；``limit=None`` 表示全市场。
        """
        cursor = (
            self.collection.find(
                {"date": trade_date},
                {"_id": 0, "market": 1, "code": 1, "amount": 1, "close": 1},
            )
            .hint("date_1")
            .max_time_ms(self.timeout_ms)
        )
        rows = list(cursor)
        rows.sort(key=lambda r: float(r.get("amount") or 0.0), reverse=True)
        if limit is not None:
            rows = rows[: int(limit)]
        return [
            {
                "security_id": f"{r['market']}{r['code']}",
                "market": r["market"],
                "code": r["code"],
                "close": float(r.get("close") or 0.0),
                "amount": float(r.get("amount") or 0.0),
            }
            for r in rows
        ]
