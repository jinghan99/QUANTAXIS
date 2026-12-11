"""Dragon strategy read-only input layer.

No writes, no index creation, no pandas. The database object is injected so
tests can use a fake/mongomock database. Missing collections are reported as
``unavailable`` and never replaced with fabricated membership.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional, Sequence

from QUANTAXIS.QAData.dragon.bars import Bar, market_of, normalize_security_id, split_security_id
from QUANTAXIS.QAIndicator.dragon.limits import st_name


class FirstDateQueryError(RuntimeError):
    """上市日查询失败；调用方必须显式降级或失败，不能把缺失当作无记录。"""

__all__ = ["BoardUniverse", "DragonInputSource"]


@dataclass
class BoardUniverse:
    status: str
    basis: str
    pit: bool
    as_of: Optional[str]
    boards: dict[str, dict[str, Any]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    age_days: Optional[int] = None
    stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "basis": self.basis,
            "pit": self.pit,
            "as_of": self.as_of,
            "board_count": len(self.boards),
            "notes": list(self.notes),
            "age_days": self.age_days,
            "stale": self.stale,
        }


class DragonInputSource:
    def __init__(self, database: Any, *, environment: str,
                 timeout_ms: int = 20_000):
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError("environment 必须显式提供")
        self.db = database
        self.environment = environment
        self.timeout_ms = int(timeout_ms)

    # ------------------------------------------------------------------ helpers
    def _find(self, collection: str, query: dict, projection: dict,
              *, sort: Optional[list[tuple[str, int]]] = None,
              limit: int = 0) -> list[dict]:
        cursor = self.db[collection].find(query, projection, max_time_ms=self.timeout_ms)
        if sort:
            cursor = cursor.sort(sort)
        if limit:
            cursor = cursor.limit(limit)
        return list(cursor)

    def _count(self, collection: str) -> int:
        try:
            return int(self.db[collection].estimated_document_count())
        except Exception:
            return 0

    # ------------------------------------------------------------------ dates
    def latest_trade_date(self) -> Optional[str]:
        for collection in ("stock_day", "stock_day_qfq"):
            row = self.db[collection].find_one(
                {}, {"date": 1}, sort=[("date", -1)], max_time_ms=self.timeout_ms)
            if row and row.get("date"):
                return str(row["date"])[:10]
        return None

    def recent_trade_dates(self, count: int = 5, *, as_of: Optional[str] = None) -> list[str]:
        count = max(1, min(int(count), 250))
        query: dict[str, Any] = {"environment": self.environment, "market": "SH"}
        if as_of:
            query["date"] = {"$lte": as_of}
        rows = self._find("trading_calendar_days", query, {"_id": 0, "date": 1},
                          sort=[("date", -1)], limit=count)
        dates = [str(row["date"])[:10] for row in rows if row.get("date")]
        if dates:
            return sorted(set(dates), reverse=True)[:count]
        # Fallback: distinct dates from stock_day via aggregation (bounded).
        try:
            pipeline = [
                {"$match": {"date": {"$lte": as_of}}} if as_of else {"$match": {}},
                {"$group": {"_id": "$date"}},
                {"$sort": {"_id": -1}},
                {"$limit": count},
            ]
            rows = list(self.db.stock_day.aggregate(pipeline, maxTimeMS=self.timeout_ms))
            dates = [str(row["_id"])[:10] for row in rows if row.get("_id")]
            return sorted(set(dates), reverse=True)[:count]
        except Exception:
            return []

    def previous_trade_date(self, as_of: str) -> Optional[str]:
        dates = self.recent_trade_dates(2, as_of=as_of)
        for value in dates:
            if value < as_of:
                return value
        return None

    # ------------------------------------------------------------------ universe
    def universe(self, *, exclude_bj: bool = True,
                 exclude_st: bool = True) -> list[dict[str, Any]]:
        rows = self._find(
            "stock_list", {},
            {"_id": 0, "code": 1, "name": 1, "market": 1, "sse": 1, "exchange": 1})
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            code = str(row.get("code") or "").strip()
            if not code.isdigit():
                continue
            market = str(row.get("market") or row.get("sse") or row.get("exchange") or "").upper()
            if market not in ("SH", "SZ", "BJ"):
                try:
                    market = market_of(code)
                except ValueError:
                    continue
            security_id = f"{market}:{code.zfill(6)}"
            raw_name = row.get("name")
            if isinstance(raw_name, bytes):
                raw_name = raw_name.decode("utf-8", "ignore")
            name = str(raw_name or "").strip() or None
            if exclude_bj and market == "BJ":
                continue
            if exclude_st and st_name(name):
                continue
            result.setdefault(security_id, {"security_id": security_id,
                                            "market": market,
                                            "code": code.zfill(6),
                                            "name": name})
        return list(result.values())

    # ------------------------------------------------------------------ bars
    def load_cross_section(self, dates: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        wanted = sorted({str(value)[:10] for value in dates if value})
        if not wanted:
            return {}
        # 20 个交易日约 11 万条：逐日查询是 N 次随机读（实测 121 docs/s），
        # 按日期区间排序流式读可顺序预取（实测 1641 docs/s，13.5x）。
        # 按 5 个交易日分块：冷块实测约 500 docs/s，5 天约 2.7 万条，单块可控。
        rows: list[dict[str, Any]] = []
        for index in range(0, len(wanted), 5):
            window = wanted[index:index + 5]
            rows.extend(self._find(
                "stock_day", {"date": {"$gte": window[0], "$lte": window[-1]}},
                {"_id": 0, "market": 1, "code": 1, "security_id": 1, "date": 1,
                 "open": 1, "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1},
                sort=[("date", 1)]))
        grouped: dict[str, list[dict[str, Any]]] = {date: [] for date in wanted}
        for row in rows:
            date = str(row.get("date") or "")[:10]
            if date not in grouped:
                continue
            market = str(row.get("market") or "")
            code = str(row.get("code") or "")
            security_id = str(row.get("security_id") or f"{market}:{code}")
            if not market:
                try:
                    market, code = split_security_id(security_id)
                except ValueError:
                    continue
            try:
                security_id = normalize_security_id(security_id)
            except ValueError:
                continue
            grouped[date].append({**row, "security_id": security_id,
                                  "market": market, "code": code})
        return grouped

    def load_bars(self, security_ids: Iterable[str], start: str, end: str,
                  *, adjust: str = "raw") -> tuple[dict[str, list[Bar]], dict[str, Any]]:
        collection = "stock_day_qfq" if adjust == "qfq" else "stock_day"
        ids = sorted({normalize_security_id(value) for value in security_ids})
        # 索引前缀：stock_day(market,code,date)；stock_day_qfq(snapshot_id,market,code,date)。
        # 后者必须先按证券取 canonical snapshot，否则 2400 万行会退化为全表扫描。
        snapshot_of: dict[str, str] = {}
        missing_snapshot: list[str] = []
        if adjust == "qfq":
            snapshot_of = self._canonical_snapshots(ids)
            missing_snapshot = [sid for sid in ids if sid not in snapshot_of]
        bars_by_sid: dict[str, list[Bar]] = {}
        groups: dict[str | None, list[str]] = {}
        for security_id in ids:
            if adjust == "qfq":
                if security_id not in snapshot_of:
                    continue
                groups.setdefault(snapshot_of[security_id], []).append(security_id)
            else:
                groups.setdefault(None, []).append(security_id)
        # 按 50 只一批用 $or 索引并集读取；不在数据库侧排序（$or 全局排序代价高，
        # 下方会按证券再排序）。逐证券单查询会退化成上万次往返，反而更慢。
        for snapshot_id, group_ids in groups.items():
            for index in range(0, len(group_ids), 50):
                chunk = group_ids[index:index + 50]
                clauses = []
                for security_id in chunk:
                    market, code = split_security_id(security_id)
                    clauses.append({"market": market, "code": code})
                query: dict[str, Any] = {"$and": [{"date": {"$gte": start, "$lte": end}},
                                                  {"$or": clauses}]}
                if snapshot_id is not None:
                    query["snapshot_id"] = snapshot_id
                rows = self._find(
                    collection, query,
                    {"_id": 0, "market": 1, "code": 1, "security_id": 1, "date": 1,
                     "open": 1, "high": 1, "low": 1, "close": 1, "vol": 1, "amount": 1})
                for row in rows:
                    market_value = str(row.get("market") or "")
                    code_value = str(row.get("code") or "")
                    security_value = str(row.get("security_id") or f"{market_value}:{code_value}")
                    bar = Bar.from_doc(row)
                    if bar is None:
                        continue
                    try:
                        security_value = normalize_security_id(security_value)
                    except ValueError:
                        continue
                    bars_by_sid.setdefault(security_value, []).append(bar)
        for values in bars_by_sid.values():
            values.sort(key=lambda item: item.date)
        all_dates = [bar.date for values in bars_by_sid.values() for bar in values]
        coverage = {
            "collection": collection,
            "adjust": adjust,
            "requested": len(ids),
            "with_bars": len(bars_by_sid),
            "bar_count": len(all_dates),
            "first_date": min(all_dates) if all_dates else None,
            "last_date": max(all_dates) if all_dates else None,
            "start": start,
            "end": end,
        }
        if adjust == "qfq":
            coverage["snapshot_missing"] = len(missing_snapshot)
            coverage["snapshots"] = len(groups)
        return bars_by_sid, coverage

    def _canonical_snapshots(self, security_ids: list[str]) -> dict[str, str]:
        """Map security_id → canonical QFQ snapshot_id (indexed security_id lookup)."""
        mapping: dict[str, str] = {}
        for index in range(0, len(security_ids), 500):
            chunk = security_ids[index:index + 500]
            rows = self._find(
                "stock_day_qfq_canonical",
                {"environment": self.environment, "status": "completed",
                 "security_id": {"$in": chunk}},
                {"_id": 0, "security_id": 1, "snapshot_id": 1})
            for row in rows:
                sid, snapshot = row.get("security_id"), row.get("snapshot_id")
                if sid and snapshot:
                    mapping[str(sid)] = str(snapshot)
        return mapping

    # ------------------------------------------------------------------ extra reads
    def load_xdxr_dates(self, security_ids: Iterable[str], start: str,
                        end: str) -> tuple[set[tuple[str, str]], str]:
        """Return ``(security_id, date)`` ex-rights dates (category 1)."""
        if self._count("stock_xdxr") == 0:
            return set(), "unavailable"
        ids = sorted({normalize_security_id(value) for value in security_ids})
        # 按 security_id 查询：stock_xdxr 只有 (security_id, event_id) 索引，
        # 按 code 过滤会退化成 19 万行全表扫描并超时。
        rows = self._find(
            "stock_xdxr",
            {"security_id": {"$in": ids},
             "category": {"$in": ["1", 1]},
             "date": {"$gte": start, "$lte": end}},
            {"_id": 0, "security_id": 1, "date": 1})
        result: set[tuple[str, str]] = set()
        for row in rows:
            security_id = row.get("security_id")
            day = str(row.get("date") or "")[:10]
            if security_id and day:
                result.add((str(security_id), day))
        return result, ("available" if rows else "empty")

    def first_dates(self, security_ids: Iterable[str]) -> dict[str, str]:
        """First collected bar date per security via the (market, code, date) index.

        每个证券一次索引 seek（日期列直接来自索引键），比 $or 聚合稳定：
        后者在 800 万行上会因分支过多退化为超时。缺少任何日线的证券不出现在结果里，
        由调用方按缺失处理，不能当成“今天上市”。
        """
        ids = sorted({normalize_security_id(value) for value in security_ids})
        result: dict[str, str] = {}
        for security_id in ids:
            market, code = split_security_id(security_id)
            try:
                row = self.db.stock_day.find_one(
                    {"market": market, "code": code}, {"date": 1},
                    sort=[("date", 1)], max_time_ms=self.timeout_ms)
            except Exception as exc:
                raise FirstDateQueryError(
                    f'stock_day 上市日查询失败（{security_id}）: {type(exc).__name__}: {exc}'
                ) from exc
            if row and row.get("date"):
                result[security_id] = str(row["date"])[:10]
        return result

    def amount_history(self, as_of: str, days: int = 250) -> list[float]:
        """Daily total amount history for M8 (oldest first)."""
        pipeline = [
            {"$match": {"date": {"$lte": as_of}}},
            {"$group": {"_id": "$date", "amount": {"$sum": "$amount"}}},
            {"$sort": {"_id": -1}},
            {"$limit": max(20, int(days))},
        ]
        try:
            rows = list(self.db.stock_day.aggregate(pipeline, maxTimeMS=self.timeout_ms))
        except Exception:
            return []
        values = [float(row["amount"]) for row in reversed(rows)
                  if row.get("amount") is not None]
        return values

    def index_trend(self, as_of: str) -> Optional[dict[str, Any]]:
        """Last 60 index closes and MA20/MA60 for M9; ``None`` when unavailable."""
        for code in ("000001", "000300", "399001"):
            rows = self._find(
                "index_day", {"code": code},
                {"_id": 0, "date": 1, "close": 1},
                sort=[("date", -1)], limit=120)
            rows = [row for row in rows
                    if str(row.get("date") or "")[:10] <= as_of]
            if len(rows) < 60:
                continue
            rows = rows[:60][::-1]
            closes = [float(row["close"]) for row in rows
                      if row.get("close") is not None]
            if len(closes) < 60:
                continue
            return {
                "code": code,
                "date": str(rows[-1].get("date"))[:10],
                "close": closes[-1],
                "ma20": sum(closes[-20:]) / 20,
                "ma60": sum(closes) / 60,
            }
        return None

    def qfq_snapshot(self) -> Optional[dict[str, Any]]:
        """Latest canonical QFQ snapshot metadata (anchor evidence)."""
        rows = self._find(
            "stock_day_qfq_canonical",
            {"environment": self.environment, "status": "completed"},
            {"_id": 0, "snapshot_id": 1, "first_date": 1, "last_date": 1},
            sort=[("last_date", -1)], limit=1)
        if not rows:
            return None
        row = rows[0]
        return {"snapshot_id": row.get("snapshot_id"),
                "first_date": row.get("first_date"),
                "last_date": row.get("last_date")}

    # ------------------------------------------------------------------ boards
    def _definition_map(self) -> dict[str, dict[str, Any]]:
        rows = self._find(
            "funnel_board_definitions", {},
            {"_id": 0, "board_id": 1, "board_name": 1, "board_type": 1,
             "board_code": 1, "source": 1})
        return {str(row.get("board_id")): row for row in rows if row.get("board_id")}

    def _pit_memberships(self, as_of: str) -> tuple[Optional[str], list[dict[str, Any]]]:
        latest = self._find(
            "funnel_board_memberships",
            {"as_of_date": {"$lte": as_of}, "active": {"$ne": False}},
            {"_id": 0, "as_of_date": 1}, sort=[("as_of_date", -1)], limit=1)
        if not latest:
            return None, []
        membership_date = str(latest[0].get("as_of_date") or "")[:10]
        if not membership_date:
            return None, []
        rows = self._find(
            "funnel_board_memberships",
            {"as_of_date": membership_date, "active": {"$ne": False}},
            {"_id": 0, "board_id": 1, "security_id": 1, "code": 1, "exchange": 1})
        return membership_date, rows

    def _snapshot_memberships(self) -> list[dict[str, Any]]:
        return self._find(
            "stock_block", {},
            {"_id": 0, "code": 1, "blockname": 1, "type": 1})

    def load_boards(self, as_of: str,
                    *, max_age_days: Optional[int] = None) -> BoardUniverse:
        definitions = self._definition_map()
        membership_date, rows = self._pit_memberships(as_of)
        boards: dict[str, dict[str, Any]] = {}
        notes: list[str] = []
        if rows:
            age_days = None
            if membership_date:
                try:
                    age_days = (date.fromisoformat(as_of)
                                - date.fromisoformat(membership_date)).days
                except ValueError:
                    age_days = None
            stale = (max_age_days is not None and age_days is not None
                     and age_days > int(max_age_days))
            for row in rows:
                board_id = str(row.get("board_id") or "")
                if not board_id:
                    continue
                definition = definitions.get(board_id, {})
                security_id = str(row.get("security_id") or "")
                if not security_id:
                    exchange = str(row.get("exchange") or "")
                    code = str(row.get("code") or "")
                    if not code:
                        continue
                    security_id = f"{exchange}:{code.zfill(6)}"
                try:
                    security_id = normalize_security_id(security_id)
                except ValueError:
                    continue
                entry = boards.setdefault(board_id, {
                    "board_id": board_id,
                    "board_name": definition.get("board_name") or board_id,
                    "board_type": definition.get("board_type") or "unknown",
                    "members": set(),
                })
                entry["members"].add(security_id)
            notes.append(f"板块成员使用 PIT 快照 {membership_date}，仅包含该日之前已采集成员。")
            if stale:
                notes.append(f"板块成员快照已 {age_days} 天，超过 {max_age_days} 天时效，降级使用。")
            return BoardUniverse(
                status="degraded" if stale else "available",
                basis="funnel_board_memberships", pit=True,
                as_of=membership_date, boards=boards, notes=notes,
                age_days=age_days, stale=stale)

        snapshot = self._snapshot_memberships()
        type_labels = {"gn": "concept", "yb": "industry"}
        for row in snapshot:
            block_type = str(row.get("type") or "").lower()
            if block_type not in type_labels:
                continue
            name = str(row.get("blockname") or "").strip()
            code = str(row.get("code") or "").strip()
            if not name or not code.isdigit():
                continue
            try:
                security_id = normalize_security_id(code)
            except ValueError:
                continue
            board_id = f"stock_block:{block_type}:{name}"
            entry = boards.setdefault(board_id, {
                "board_id": board_id,
                "board_name": name,
                "board_type": type_labels[block_type],
                "members": set(),
            })
            entry["members"].add(security_id)
        if boards:
            notes.append("未找到 funnel_board_memberships 的 PIT 快照，退回 stock_block 当前快照；"
                         "该口径不是历史 PIT，不能用于历史回测。")
            return BoardUniverse(status="degraded", basis="stock_block",
                                 pit=False, as_of=None, boards=boards, notes=notes)
        return BoardUniverse(status="unavailable", basis="none", pit=False,
                             as_of=None, boards={},
                             notes=["funnel_board_memberships 与 stock_block 均无可用板块成员。"])

    # ------------------------------------------------------------------ coverage
    def coverage(self) -> dict[str, Any]:
        return {
            "stock_list": self._count("stock_list"),
            "stock_day": self._count("stock_day"),
            "stock_day_qfq": self._count("stock_day_qfq"),
            "stock_day_qfq_canonical": self._count("stock_day_qfq_canonical"),
            "stock_xdxr": self._count("stock_xdxr"),
            "index_day": self._count("index_day"),
            "funnel_board_memberships": self._count("funnel_board_memberships"),
            "stock_block": self._count("stock_block"),
            "lhb": self._count("lhb"),
            "stock_min": self._count("stock_min"),
        }
