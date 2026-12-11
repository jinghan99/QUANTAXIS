"""信号消息、设置与投递回执的持久化（``QASU`` 写入职责）。

集合契约（均为新增集合，不改动既有行情/账户集合）
------------------------------------------------
``signal_messages``
    一条消息一个文档，``_id``/``message_id`` = ``环境|渠道|证券|信号类型|信号日期``。
    首次投递写 ``created_at``/``delivered_at``/``read_at=null``；重复投递只更新内容与
    ``updated_at``，不清空已读状态。索引：``message_id`` 唯一、``environment+delivered_at``、
    ``environment+signal_date``、``environment+read_at``、``environment+channel``、
    ``environment+security_id``。

``signal_settings``
    单文档 ``_id='default'``，按环境保存渠道/类型/参数/范围/最低严重度。

``signal_deliveries``
    每次投递一个回执，含逐来源状态、计数、耗时与设置哈希；``_id=delivery_id``。

所有读查询都带 ``max_time_ms``；写入都是单文档或有限批量 upsert，受客户端超时约束，
不导入行情数据、不执行策略计算。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from pymongo import ASCENDING, DESCENDING, UpdateOne

from QUANTAXIS.QAStrategy.signals.contracts import (SEVERITIES, SEVERITY_ORDER,
                                                    catalog as signal_catalog,
                                                    merge_settings)

__all__ = ["SignalRepository", "SignalRepositoryError", "MESSAGES", "SETTINGS", "DELIVERIES"]

MESSAGES = "signal_messages"
SETTINGS = "signal_settings"
DELIVERIES = "signal_deliveries"


class SignalRepositoryError(RuntimeError):
    """信号存储不可用（HTTP 503）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _severity_filter(minimum: str) -> List[str]:
    if minimum not in SEVERITIES:
        raise ValueError(f"severity_min 可选：{SEVERITIES}")
    return [name for name in SEVERITIES if SEVERITY_ORDER[name] >= SEVERITY_ORDER[minimum]]


class SignalRepository:
    def __init__(self, database: Any, *, environment: str | None = None,
                 timeout_ms: int = 15000) -> None:
        self.db = database
        from QUANTAXIS.QAUtil.runtime_env import resolve_environment

        self.environment = resolve_environment(environment)
        self.timeout_ms = int(timeout_ms)
        self.messages = database[MESSAGES]
        self.settings_collection = database[SETTINGS]
        self.deliveries = database[DELIVERIES]
        self._ensured = False

    # ------------------------------------------------------------------ indexes
    def initialize(self) -> None:
        if self._ensured:
            return
        self.messages.create_index([("message_id", ASCENDING)], unique=True,
                                   name="message_id_1")
        self.messages.create_index([("environment", ASCENDING), ("delivered_at", DESCENDING)],
                                   name="env_delivered_1")
        self.messages.create_index([("environment", ASCENDING), ("signal_date", DESCENDING)],
                                   name="env_signal_date_1")
        self.messages.create_index([("environment", ASCENDING), ("read_at", ASCENDING),
                                    ("delivered_at", DESCENDING)], name="env_read_1")
        self.messages.create_index([("environment", ASCENDING), ("channel", ASCENDING),
                                    ("delivered_at", DESCENDING)], name="env_channel_1")
        self.messages.create_index([("environment", ASCENDING), ("security_id", ASCENDING)],
                                   name="env_security_1")
        self.deliveries.create_index([("environment", ASCENDING), ("started_at", DESCENDING)],
                                     name="env_started_1")
        self._ensured = True

    # ------------------------------------------------------------------ settings
    def settings(self) -> Dict[str, Any]:
        self.initialize()
        doc = self.settings_collection.find_one(
            {"_id": "default"}, {"_id": 0}, max_time_ms=self.timeout_ms) or {}
        merged = merge_settings(doc, {})
        merged["updated_at"] = doc.get("updated_at")
        merged["updated_by"] = doc.get("updated_by")
        merged["environment"] = self.environment
        return merged

    def save_settings(self, payload: Mapping[str, Any], *, updated_by: str = "user") -> Dict[str, Any]:
        self.initialize()
        current = self.settings()
        merged = merge_settings(current, payload)
        now = _now()
        self.settings_collection.update_one(
            {"_id": "default"},
            {"$set": {**merged, "environment": self.environment, "updated_at": now,
                      "updated_by": updated_by},
             "$setOnInsert": {"created_at": now}},
            upsert=True,
        )
        return {**merged, "environment": self.environment,
                "updated_at": now, "updated_by": updated_by}

    def catalog(self) -> Dict[str, Any]:
        return signal_catalog()

    # ------------------------------------------------------------------ messages
    def upsert_messages(self, documents: Sequence[Mapping[str, Any]], *,
                        delivered_at: Optional[str] = None) -> Dict[str, int]:
        """幂等批量写入；``delivered_at`` 只在首次插入时写入。"""
        self.initialize()
        rows = [dict(document) for document in documents]
        if not rows:
            return {"inserted": 0, "updated": 0}
        now = _now()
        delivered = delivered_at or now
        pairs = []
        for row in rows:
            message_id = str(row.get("_id") or row.get("message_id") or "")
            if not message_id:
                raise SignalRepositoryError("消息缺少 _id/message_id")
            payload = {key: value for key, value in row.items() if key not in ("_id", "message_id")}
            payload["updated_at"] = now
            pairs.append((
                {"_id": message_id},
                {"$set": payload,
                 "$setOnInsert": {"message_id": message_id, "created_at": now,
                                  "delivered_at": delivered, "read_at": None}},
            ))
        try:
            result = self.messages.bulk_write(
                [UpdateOne(criteria, update, upsert=True) for criteria, update in pairs],
                ordered=False)
            inserted = int(result.upserted_count or 0)
        except TypeError:
            # 某些内存/兼容驱动不支持 bulk_write 的 UpdateOne；逐条 upsert 语义相同。
            inserted = 0
            for criteria, update in pairs:
                result = self.messages.update_one(criteria, update, upsert=True)
                inserted += int(result.upserted_id is not None)
        return {"inserted": inserted, "updated": len(pairs) - inserted}

    def _query(self, *, channel: str = "all", scope: str = "all", unread: bool = False,
               severity_min: str = "info",
               types: Optional[Sequence[tuple]] = None,
               scopes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        query: Dict[str, Any] = {"environment": self.environment}
        if channel != "all":
            if channel not in signal_catalog()["channels"]:
                raise ValueError(f"未知渠道：{channel}")
            query["channel"] = channel
        if scope != "all":
            if scope not in ("position", "watchlist", "other"):
                raise ValueError(f"未知范围：{scope}")
            query["scope"] = scope
        if unread:
            query["read_at"] = None
        query["severity"] = {"$in": _severity_filter(severity_min)}
        if scopes is not None:
            allowed = [item for item in scopes if item in ("position", "watchlist", "other")]
            query["scope"] = {"$in": allowed} if allowed else {"$in": []}
        if types is not None:
            pairs = [{"channel": str(item[0]), "signal_type": str(item[1])}
                     for item in types if item and len(item) == 2]
            if not pairs:
                query["_id"] = {"$in": []}  # 全部渠道/类型被关闭：不显示任何消息
            else:
                query["$or"] = pairs
        return query

    def list_messages(self, *, limit: int = 20, offset: int = 0, channel: str = "all",
                      scope: str = "all", unread: bool = False,
                      severity_min: str = "info",
                      types: Optional[Sequence[tuple]] = None,
                      scopes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        self.initialize()
        if not 1 <= int(limit) <= 100:
            raise ValueError("limit 需在 1~100")
        if not 0 <= int(offset) <= 10000:
            raise ValueError("offset 需在 0~10000")
        query = self._query(channel=channel, scope=scope, unread=unread,
                            severity_min=severity_min, types=types, scopes=scopes)
        total = int(self.messages.count_documents(query, maxTimeMS=self.timeout_ms))
        cursor = (self.messages.find(query, {"_id": 0}, max_time_ms=self.timeout_ms)
                  .sort([("delivered_at", DESCENDING), ("signal_date", DESCENDING),
                         ("security_id", ASCENDING)])
                  .skip(int(offset)).limit(int(limit)))
        items = [dict(row) for row in cursor]
        unread_query = self._query(unread=True, severity_min=severity_min,
                                   types=types, scopes=scopes)
        unread_count = int(self.messages.count_documents(
            unread_query, maxTimeMS=self.timeout_ms))
        total_all = int(self.messages.count_documents(
            {"environment": self.environment}, maxTimeMS=self.timeout_ms))
        return {"items": items, "total": total, "unread": unread_count,
                "total_all": total_all, "limit": int(limit), "offset": int(offset),
                "channel": channel, "scope": scope, "severity_min": severity_min,
                "unread_only": bool(unread)}

    def summary(self, *, severity_min: str = "info",
                types: Optional[Sequence[tuple]] = None,
                scopes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        self.initialize()
        base = self._query(severity_min=severity_min, types=types, scopes=scopes)
        by_channel: Dict[str, int] = {}
        for row in self.messages.aggregate([
            {"$match": base},
            {"$group": {"_id": "$channel", "count": {"$sum": 1}}},
        ], maxTimeMS=self.timeout_ms):
            by_channel[str(row["_id"])] = int(row["count"])
        by_scope: Dict[str, int] = {}
        for row in self.messages.aggregate([
            {"$match": base},
            {"$group": {"_id": "$scope", "count": {"$sum": 1}}},
        ], maxTimeMS=self.timeout_ms):
            by_scope[str(row["_id"])] = int(row["count"])
        return {
            "total": int(self.messages.count_documents(base, maxTimeMS=self.timeout_ms)),
            "unread": int(self.messages.count_documents(
                {**base, "read_at": None}, maxTimeMS=self.timeout_ms)),
            "by_channel": by_channel,
            "by_scope": by_scope,
        }

    def mark_read(self, message_ids: Iterable[str]) -> int:
        self.initialize()
        ids = [str(item) for item in message_ids if str(item).strip()]
        if not ids:
            return 0
        if len(ids) > 200:
            raise ValueError("一次最多标记 200 条消息")
        result = self.messages.update_many(
            {"environment": self.environment, "_id": {"$in": ids}, "read_at": None},
            {"$set": {"read_at": _now()}},
        )
        return int(result.modified_count or 0)

    def mark_all_read(self) -> int:
        self.initialize()
        result = self.messages.update_many(
            {"environment": self.environment, "read_at": None},
            {"$set": {"read_at": _now()}},
        )
        return int(result.modified_count or 0)

    # ------------------------------------------------------------------ deliveries
    def record_delivery(self, receipt: Mapping[str, Any]) -> None:
        self.initialize()
        document = dict(receipt)
        document.pop("items", None)
        document["_id"] = str(document.get("delivery_id"))
        document["recorded_at"] = _now()
        self.deliveries.update_one({"_id": document["_id"]}, {"$set": document}, upsert=True)

    def latest_delivery(self) -> Optional[Dict[str, Any]]:
        self.initialize()
        row = self.deliveries.find_one(
            {"environment": self.environment}, {"_id": 0},
            sort=[("started_at", DESCENDING)], max_time_ms=self.timeout_ms)
        return dict(row) if row else None

    def recent_deliveries(self, limit: int = 5) -> List[Dict[str, Any]]:
        self.initialize()
        if not 1 <= int(limit) <= 50:
            raise ValueError("limit 需在 1~50")
        return [dict(row) for row in self.deliveries.find(
            {"environment": self.environment}, {"_id": 0},
            max_time_ms=self.timeout_ms).sort(
                [("started_at", DESCENDING)]).limit(int(limit))]
