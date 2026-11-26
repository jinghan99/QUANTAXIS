"""用户自选关注（``quantaxis.chan_watchlist``）持久化。

职责边界（AGENTS.md §4.1）：写入与幂等规则归 QASU；结构计算与排序不得写在这里。

集合契约
--------
- 集合：``chan_watchlist``（与行情库同库，新增集合，不影响既有集合）
- 唯一索引：``security_id``（唯一）——加自选用原子 upsert，重复点击不会产生重复文档
- 字段：``security_id`` / ``name`` / ``note`` / ``source`` / ``created_at`` / ``updated_at``

写入只发生在用户显式点击「加自选 / 移除」时，单文档操作，不批量、不碰行情集合。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List

from pymongo import ASCENDING, ReturnDocument

__all__ = ["WatchlistRepository", "WatchlistError", "SECURITY_ID_RE", "COLLECTION"]

COLLECTION = "chan_watchlist"
SECURITY_ID_RE = re.compile(r"^(SH|SZ|BJ)\d{6}$")
MAX_NOTE = 120


class WatchlistError(ValueError):
    """参数非法（映射为 HTTP 400）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WatchlistRepository:
    def __init__(self, database, collection: str = COLLECTION):
        self.database = database
        self.name = collection
        self._ensured = False

    @property
    def collection(self):
        return self.database[self.name]

    def ensure_indexes(self) -> None:
        """幂等创建唯一索引；只在首次使用时执行一次。"""
        if self._ensured:
            return
        self.collection.create_index(
            [("security_id", ASCENDING)], unique=True, name="security_id_1"
        )
        self._ensured = True

    def list(self, limit: int = 200) -> List[Dict[str, object]]:
        self.ensure_indexes()
        rows = self.collection.find({}, {"_id": 0}).sort("updated_at", -1).limit(limit)
        return [dict(row) for row in rows]

    def add(self, security_id: str, name: str = "", note: str = "") -> Dict[str, object]:
        security_id = self.normalize(security_id)
        if len(note or "") > MAX_NOTE:
            raise WatchlistError(f"note 不得超过 {MAX_NOTE} 字")
        self.ensure_indexes()
        now = _now()
        set_fields = {"source": "user", "updated_at": now}
        # 空值不覆盖已有名称/备注：重复加自选不应把用户写过的内容清空
        if (name or "").strip():
            set_fields["name"] = name.strip()
        if (note or "").strip():
            set_fields["note"] = note.strip()
        # 同一字段不得同时出现在 $set 与 $setOnInsert，否则 MongoDB 报
        # "would create a conflict at 'name'"（OperationFailure）
        insert_only = {"security_id": security_id, "created_at": now}
        if "name" not in set_fields:
            insert_only["name"] = ""
        if "note" not in set_fields:
            insert_only["note"] = ""
        doc = self.collection.find_one_and_update(
            {"security_id": security_id},
            {"$set": set_fields, "$setOnInsert": insert_only},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
        return dict(doc)

    def remove(self, security_id: str) -> bool:
        security_id = self.normalize(security_id)
        self.ensure_indexes()
        result = self.collection.delete_one({"security_id": security_id})
        return bool(result.deleted_count)

    @staticmethod
    def normalize(security_id: str) -> str:
        text = (security_id or "").strip().upper().replace(":", "")
        if not SECURITY_ID_RE.match(text):
            raise WatchlistError("security_id 需形如 SH600000")
        return text
