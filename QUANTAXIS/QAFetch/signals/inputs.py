"""信号投递的只读输入：持仓、自选、VPA 扫描、漏斗候选、最后收盘价。

职责边界（AGENTS.md §4.1）：本模块只读取已采集数据与已保存业务集合，返回
显式结构；不做评分、不写库、不补默认值。缺失时返回空结构 + ``notes``，由策略层
决定消息与回执，而不是在这里伪造数据。
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = ["SignalsInputSource", "normalize_security_id", "SECURITY_ID_RE"]

SECURITY_ID_RE = re.compile(r"^(SH|SZ|BJ)\d{6}$")
_RAW_ID_RE = re.compile(r"^(?:(SH|SZ|BJ):?)?(\d{6})$")


def normalize_security_id(raw: Any) -> Optional[str]:
    """把 ``SH600000`` / ``SH:600000`` / ``600000`` 统一成 ``SH:600000``。"""
    text = str(raw or "").strip().upper()
    match = _RAW_ID_RE.match(text)
    if not match:
        return None
    market, code = match.group(1), match.group(2)
    if not market:
        if code.startswith("6"):
            market = "SH"
        elif code.startswith(("4", "8", "9")):
            market = "BJ"
        else:
            market = "SZ"
    return f"{market}:{code}"


def _decimal(value: Any) -> Optional[Decimal]:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


class SignalsInputSource:
    """只读数据源；所有查询都带超时与上限。"""

    def __init__(self, database: Any, realtime_database: Any = None, *,
                 environment: str = "dev", timeout_ms: int = 15000) -> None:
        self.db = database
        self.realtime = realtime_database if realtime_database is not None else getattr(
            getattr(database, "client", None), "QAREALTIME", None)
        self.environment = environment
        self.timeout_ms = int(timeout_ms)

    # ------------------------------------------------------------------ calendar
    def latest_trade_date(self) -> Optional[str]:
        """``stock_day`` 最新交易日（走 ``date_1`` 索引）。"""
        row = self.db.stock_day.find_one(
            {}, {"_id": 0, "date": 1}, sort=[("date", -1)], max_time_ms=self.timeout_ms)
        return str(row["date"]) if row and row.get("date") else None

    # ------------------------------------------------------------------ watchlist
    def watchlist(self) -> Dict[str, str]:
        """``chan_watchlist`` → ``{SH:603986: 兆易创新}``。"""
        items: Dict[str, str] = {}
        for row in self.db.chan_watchlist.find(
                {}, {"_id": 0, "security_id": 1, "name": 1},
                max_time_ms=self.timeout_ms).limit(500):
            security_id = normalize_security_id(row.get("security_id"))
            if security_id:
                items[security_id] = str(row.get("name") or "")
        return items

    # ------------------------------------------------------------------ positions
    def positions(self) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
        """合并回测/实时账户持仓与漏斗模拟盘计划，按证券聚合。"""
        notes: List[str] = []
        merged: Dict[str, Dict[str, Any]] = {}

        def add(security_id: str, *, name: str, quantity: Any, average: Any,
                model: str, cookie: str) -> None:
            security_id = normalize_security_id(security_id) or ""
            if not security_id:
                return
            entry = merged.setdefault(security_id, {
                "security_id": security_id, "name": "", "quantity": Decimal("0"),
                "accounts": [], "plans": [], "cost": Decimal("0"),
            })
            qty = _decimal(quantity) or Decimal("0")
            price = _decimal(average)
            entry["quantity"] += qty
            if price is not None and qty > 0:
                entry["cost"] += price * qty
            if name and not entry["name"]:
                entry["name"] = name
            entry["accounts"].append({
                "model": model, "account_cookie": cookie,
                "quantity": float(qty), "average_price": float(price) if price is not None else None,
                "name": name,
            })

        latest: Dict[str, dict] = {}
        try:
            for doc in self.db.history.find(
                    {"positions": {"$exists": True, "$ne": {}}},
                    {"account_cookie": 1, "positions": 1, "trading_day": 1},
                    max_time_ms=self.timeout_ms):
                cookie = str(doc.get("account_cookie") or "")
                current = latest.get(cookie)
                if current is None or str(doc.get("trading_day") or "") > str(
                        current.get("trading_day") or ""):
                    latest[cookie] = doc
        except Exception as exc:  # noqa: BLE001 - 回测账户读取失败要在回执中可见
            notes.append(f"回测账户持仓读取失败：{type(exc).__name__}")
        for cookie, doc in latest.items():
            for security_id, item in (doc.get("positions") or {}).items():
                add(security_id, name=str(item.get("name") or ""),
                    quantity=item.get("quantity"), average=item.get("average_price"),
                    model="backtest", cookie=cookie)

        if self.realtime is not None:
            try:
                for doc in self.realtime.account.find(
                        {"positions": {"$exists": True, "$ne": {}}},
                        {"account_cookie": 1, "positions": 1},
                        max_time_ms=self.timeout_ms):
                    cookie = str(doc.get("account_cookie") or "")
                    for security_id, item in (doc.get("positions") or {}).items():
                        add(security_id, name=str(item.get("name") or ""),
                            quantity=item.get("quantity"), average=item.get("average_price"),
                            model="realtime", cookie=cookie)
            except Exception as exc:  # noqa: BLE001
                notes.append(f"实时账户持仓读取失败：{type(exc).__name__}")
        else:
            notes.append("未配置实时账户库（QAREALTIME），只统计回测账户")

        filled: Dict[str, Dict[str, Any]] = {}
        for security_id, entry in merged.items():
            quantity = entry["quantity"]
            average = (entry["cost"] / quantity) if quantity > 0 and entry["cost"] > 0 else None
            filled[security_id] = {
                "security_id": security_id,
                "name": entry["name"],
                "quantity": float(quantity),
                "average_price": float(round(average, 4)) if average is not None else None,
                "accounts": entry["accounts"],
                "plans": entry["plans"],
            }

        try:
            for plan in self.db.funnel_position_tasks.find(
                    {"status": {"$in": ["pending_entry", "open"]}},
                    {"_id": 0, "security_id": 1, "name": 1, "stop_price": 1,
                     "target_price": 1, "entry_limit": 1, "as_of_date": 1,
                     "run_id": 1, "status": 1},
                    max_time_ms=self.timeout_ms):
                security_id = normalize_security_id(plan.get("security_id"))
                if not security_id:
                    continue
                entry = filled.setdefault(security_id, {
                    "security_id": security_id, "name": str(plan.get("name") or ""),
                    "quantity": 0.0, "average_price": None, "accounts": [], "plans": [],
                })
                if not entry["name"]:
                    entry["name"] = str(plan.get("name") or "")
                entry["plans"].append({
                    "run_id": plan.get("run_id"),
                    "status": plan.get("status"),
                    "entry_limit": plan.get("entry_limit"),
                    "stop_price": plan.get("stop_price"),
                    "target_price": plan.get("target_price"),
                    "as_of_date": plan.get("as_of_date"),
                })
        except Exception as exc:  # noqa: BLE001
            notes.append(f"模拟盘计划读取失败：{type(exc).__name__}")

        return filled, notes

    # ------------------------------------------------------------------ closes
    def last_closes(self, security_ids: Iterable[str], as_of: str) -> Dict[str, Dict[str, Any]]:
        """每只证券截至 ``as_of`` 的最近一根日线收盘（缺失即不在结果里）。"""
        out: Dict[str, Dict[str, Any]] = {}
        for security_id in security_ids:
            market, _, code = str(security_id).partition(":")
            if not market or not code:
                continue
            row = self.db.stock_day.find_one(
                {"market": market, "code": code, "date": {"$lte": as_of}},
                {"_id": 0, "date": 1, "close": 1}, sort=[("date", -1)],
                max_time_ms=self.timeout_ms)
            if row and row.get("close"):
                out[security_id] = {"date": row.get("date"), "close": float(row["close"])}
        return out

    # ------------------------------------------------------------------ VPA
    def _vpa_as_of(self) -> Optional[str]:
        row = self.db.vpa_daily_scans.find_one(
            {"environment": self.environment},
            {"_id": 0, "as_of_date": 1}, sort=[("as_of_date", -1)],
            max_time_ms=self.timeout_ms)
        return str(row["as_of_date"]) if row and row.get("as_of_date") else None

    def vpa_scans_for(self, security_ids: Sequence[str]) -> Dict[str, Any]:
        """指定证券在最新 VPA 数据日的扫描文档。"""
        as_of = self._vpa_as_of()
        if not as_of or not security_ids:
            return {"status": "unavailable", "as_of": as_of, "scans": [],
                    "notes": ["VPA 日线扫描尚无结果"]}
        rows = list(self.db.vpa_daily_scans.find(
            {"environment": self.environment, "as_of_date": as_of,
             "security_id": {"$in": list(security_ids)}},
            {"_id": 0, "security_id": 1, "name": 1, "as_of_date": 1, "bias": 1,
             "attention_score": 1, "alerts": 1, "latest_events": 1, "event_count": 1,
             "last_close": 1, "probability": 1, "evidence_strength": 1, "coverage": 1,
             "status": 1, "run_id": 1},
            max_time_ms=self.timeout_ms))
        missing = sorted(set(security_ids) - {str(row.get("security_id")) for row in rows})
        notes = [f"{len(missing)} 只证券在该数据日无扫描结果"] if missing else []
        return {"status": "available" if rows else "unavailable",
                "as_of": as_of, "scans": rows, "missing": missing, "notes": notes}

    def vpa_directional(self, limit: int = 100) -> Dict[str, Any]:
        """最新数据日的方向性扫描（偏多/偏空判定或数据日方向事件），按关注度截断。"""
        as_of = self._vpa_as_of()
        if not as_of:
            return {"status": "unavailable", "as_of": None, "scans": [],
                    "directional": 0, "notes": ["VPA 日线扫描尚无结果"]}
        query = {
            "environment": self.environment, "as_of_date": as_of,
            "status": {"$in": ["completed", "partial"]},
            "$or": [
                {"bias": {"$in": ["bullish", "bearish"]}},
                {"latest_events": {"$elemMatch": {
                    "observed_on": as_of,
                    "direction": {"$in": ["bullish", "bearish"]}}}},
            ],
        }
        total = int(self.db.vpa_daily_scans.count_documents(query, maxTimeMS=self.timeout_ms))
        rows = list(self.db.vpa_daily_scans.find(
            query,
            {"_id": 0, "security_id": 1, "name": 1, "as_of_date": 1, "bias": 1,
             "attention_score": 1, "alerts": 1, "latest_events": 1, "event_count": 1,
             "last_close": 1, "probability": 1, "evidence_strength": 1, "coverage": 1,
             "status": 1, "run_id": 1},
            max_time_ms=self.timeout_ms).sort(
                [("attention_score", -1), ("security_id", 1)]).limit(int(limit)))
        return {"status": "available" if rows else "unavailable", "as_of": as_of,
                "scans": rows, "directional": total,
                "notes": ([f"方向性扫描 {total} 条，按关注度取前 {limit} 条"]
                          if total > limit else [])}

    def vpa_summary(self, as_of: Optional[str] = None) -> Dict[str, Any]:
        """扫描覆盖概况（用于设置页展示「其他」范围的数据日与条数）。"""
        as_of = as_of or self._vpa_as_of()
        if not as_of:
            return {"as_of": None, "total": 0, "bullish": 0, "bearish": 0, "status": "unavailable"}
        base = {"environment": self.environment, "as_of_date": as_of}
        return {
            "as_of": as_of,
            "total": int(self.db.vpa_daily_scans.count_documents(base, maxTimeMS=self.timeout_ms)),
            "bullish": int(self.db.vpa_daily_scans.count_documents(
                {**base, "bias": "bullish"}, maxTimeMS=self.timeout_ms)),
            "bearish": int(self.db.vpa_daily_scans.count_documents(
                {**base, "bias": "bearish"}, maxTimeMS=self.timeout_ms)),
            "status": "available",
        }

    # ------------------------------------------------------------------ funnel
    def funnel_summary(self) -> Optional[Dict[str, Any]]:
        """最近一次执行完毕的漏斗扫描概况（不加载候选明细）。"""
        run = self.db.funnel_scan_runs.find_one(
            {"environment": self.environment, "status": {"$in": ["completed", "partial"]}},
            {"_id": 0, "run_id": 1, "status": 1, "parameters": 1},
            sort=[("created_at", -1)], max_time_ms=self.timeout_ms)
        if not run or not run.get("run_id"):
            return None
        base = {"run_id": str(run["run_id"]), "environment": self.environment}
        buy = int(self.db.funnel_scan_candidates.count_documents(
            {**base, "signal": "buy"}, maxTimeMS=self.timeout_ms))
        watch = int(self.db.funnel_scan_candidates.count_documents(
            {**base, "signal": "watch"}, maxTimeMS=self.timeout_ms))
        return {"run_id": run["run_id"], "status": run.get("status"),
                "as_of": (run.get("parameters") or {}).get("as_of_date"),
                "buy": buy, "watch": watch, "candidates": buy + watch}

    def funnel_latest(self, max_candidates: int = 200) -> Optional[Dict[str, Any]]:
        """最近一次 completed/partial 扫描的运行信息与买入/观察候选。"""
        run = self.db.funnel_scan_runs.find_one(
            {"environment": self.environment, "status": {"$in": ["completed", "partial"]}},
            {"_id": 0, "run_id": 1, "status": 1, "parameters": 1, "created_at": 1,
             "finished_at": 1},
            sort=[("created_at", -1)], max_time_ms=self.timeout_ms)
        if not run or not run.get("run_id"):
            return None
        run_id = str(run["run_id"])
        base = {"run_id": run_id, "environment": self.environment}
        run["counts"] = {
            "buy": int(self.db.funnel_scan_candidates.count_documents(
                {**base, "signal": "buy"}, maxTimeMS=self.timeout_ms)),
            "watch": int(self.db.funnel_scan_candidates.count_documents(
                {**base, "signal": "watch"}, maxTimeMS=self.timeout_ms)),
        }
        run["candidates"] = list(self.db.funnel_scan_candidates.find(
            {**base, "signal": {"$in": ["buy", "watch"]}},
            {"_id": 0, "security_id": 1, "name": 1, "signal": 1, "scores": 1,
             "sector": 1, "profile_type": 1, "production_eligible": 1,
             "capacity_pass": 1, "reasons": 1},
            max_time_ms=self.timeout_ms).sort(
                [("signal", 1), ("scores.final_rank", -1)]).limit(int(max_candidates)))
        return run
