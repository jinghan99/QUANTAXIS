"""D4：模拟盘台账落库（``chan_paper_*``，QASU 职责）。

集合契约（2026-11-15 用户确认后启用）
------------------------------------
三张集合，均以 ``(environment, run_id, as_of)`` 为唯一键做原子 upsert，
重复执行不会产生重复文档（幂等）；``_id`` 不入业务字段。

| 集合 | 语义 | 主要字段 |
|---|---|---|
| ``chan_paper_orders`` | 收盘作业产出的**次日委托** | environment, run_id, as_of, generated_at, digest, orders[], count, updated_at |
| ``chan_paper_fills`` | 开盘确认的**成交对账** | environment, run_id, as_of, generated_at, status(pass/fail), expected, executed, missing[], unexpected[], payload, updated_at |
| ``chan_paper_accounts`` | 收盘后的**账户快照**（续跑依据） | environment, run_id, as_of, status, cash, holdings(map), holdings_count, resumed, pending_orders[], account_state, updated_at |

时间语义：``as_of`` 是**交易日**（``YYYY-MM-DD``，Asia/Shanghai 口径），
``generated_at`` 是本地生成时间（带时区），二者不混用。
证券身份：``holdings`` 的键与 ``orders[].symbol`` 均为 ``SH600000`` 形式（市场+代码）。
查询索引：唯一键 ``(environment, run_id, as_of)``；另建
``(environment, as_of)`` 供"最近一份账户快照"查询。

写入边界：只写这三个集合，不写行情/结构集合；本地 JSON 台账仍保留，
数据库写入失败会显式抛错，不静默降级为"成功"。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Optional

from pymongo import ASCENDING, DESCENDING

__all__ = [
    "PaperLedgerStore",
    "PaperLedgerError",
    "ORDERS_COLLECTION",
    "FILLS_COLLECTION",
    "ACCOUNTS_COLLECTION",
]

ORDERS_COLLECTION = "chan_paper_orders"
FILLS_COLLECTION = "chan_paper_fills"
ACCOUNTS_COLLECTION = "chan_paper_accounts"

ENVIRONMENTS = ("dev", "prod", "test")
AS_OF_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class PaperLedgerError(ValueError):
    """参数或写入结果非法（不吞异常）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class PaperLedgerStore:
    """三张台账集合的写入/读取入口。"""

    database: object
    environment: str | None = None

    def __post_init__(self) -> None:
        if self.environment is None:
            from QUANTAXIS.QAUtil.runtime_env import current_environment

            self.environment = current_environment()
        if self.environment not in ENVIRONMENTS:
            raise PaperLedgerError(f"environment 必须是 {ENVIRONMENTS}")
        self._ensured = False

    # ------------------------------------------------------------------
    @property
    def orders(self):
        return self.database[ORDERS_COLLECTION]

    @property
    def fills(self):
        return self.database[FILLS_COLLECTION]

    @property
    def accounts(self):
        return self.database[ACCOUNTS_COLLECTION]

    def ensure_indexes(self) -> None:
        """幂等建索引：唯一键 + 最近账户查询索引。"""
        if self._ensured:
            return
        for collection in (self.orders, self.fills, self.accounts):
            collection.create_index(
                [("environment", ASCENDING), ("run_id", ASCENDING), ("as_of", ASCENDING)],
                unique=True,
                name="environment_1_run_id_1_as_of_1",
            )
        self.accounts.create_index(
            [("environment", ASCENDING), ("as_of", DESCENDING)],
            name="environment_1_as_of_-1",
        )
        self.fills.create_index(
            [("environment", ASCENDING), ("as_of", DESCENDING)],
            name="environment_1_as_of_-1",
        )
        self._ensured = True

    # ------------------------------------------------------------------
    def _key(self, payload: dict) -> dict:
        run_id = str(payload.get("run_id") or "").strip()
        as_of = str(payload.get("as_of") or "").strip()
        if not run_id:
            raise PaperLedgerError("缺少 run_id")
        if not AS_OF_RE.match(as_of):
            raise PaperLedgerError(f"as_of 必须是 YYYY-MM-DD，实际 {as_of!r}")
        return {"environment": self.environment, "run_id": run_id, "as_of": as_of}

    def save_orders(self, payload: dict) -> dict:
        """收盘作业：次日委托（幂等 upsert）。"""
        self.ensure_indexes()
        key = self._key(payload)
        orders = list(payload.get("orders") or [])
        doc = {
            **key,
            "generated_at": payload.get("generated_at") or _now(),
            "digest": payload.get("digest"),
            "orders": orders,
            "count": len(orders),
            "updated_at": _now(),
        }
        self.orders.update_one(key, {"$set": doc}, upsert=True)
        return doc

    def save_fills(self, payload: dict) -> dict:
        """开盘确认：成交对账结果（含差异清单）。"""
        self.ensure_indexes()
        key = self._key(payload)
        doc = {
            **key,
            "generated_at": payload.get("generated_at") or _now(),
            "status": payload.get("status", "fail"),
            "expected": int(payload.get("expected") or 0),
            "executed": int(payload.get("executed") or 0),
            "missing": list(payload.get("missing") or []),
            "unexpected": list(payload.get("unexpected") or []),
            "matched": list(payload.get("matched") or []),
            "rejections": list(payload.get("rejections") or []),
            "updated_at": _now(),
        }
        self.fills.update_one(key, {"$set": doc}, upsert=True)
        return doc

    def save_account(self, payload: dict, account_state: Optional[dict] = None) -> dict:
        """收盘后的账户快照（``account_state`` 为完整续跑状态）。"""
        self.ensure_indexes()
        key = self._key(payload)
        summary = payload.get("account") or {}
        state = account_state if account_state is not None else payload.get("account_state") or {}
        doc = {
            **key,
            "generated_at": payload.get("generated_at") or _now(),
            "status": summary.get("status", "available"),
            "cash": summary.get("cash"),
            "holdings_count": summary.get("holdings", len(state.get("holdings") or {})),
            "resumed": bool(summary.get("resumed", False)),
            "pending_orders": list(payload.get("orders") or []),
            "account_state": state,
            "updated_at": _now(),
        }
        self.accounts.update_one(key, {"$set": doc}, upsert=True)
        return doc

    # ------------------------------------------------------------------
    def latest_account(self, as_of: Optional[str] = None) -> Optional[dict]:
        """读取 ``as_of`` 之前（不含）最近一份账户快照。"""
        self.ensure_indexes()
        query = {"environment": self.environment}
        if as_of is not None:
            if not AS_OF_RE.match(as_of):
                raise PaperLedgerError(f"as_of 必须是 YYYY-MM-DD，实际 {as_of!r}")
            query["as_of"] = {"$lt": as_of}
        return self.accounts.find_one(query, sort=[("as_of", DESCENDING)])

    def load_orders(self, as_of: str) -> Optional[dict]:
        self.ensure_indexes()
        key = {"environment": self.environment, "as_of": as_of}
        return self.orders.find_one(key, sort=[("updated_at", DESCENDING)])

    def counts(self) -> Dict[str, int]:
        self.ensure_indexes()
        return {
            "orders": self.orders.count_documents({"environment": self.environment}),
            "fills": self.fills.count_documents({"environment": self.environment}),
            "accounts": self.accounts.count_documents({"environment": self.environment}),
        }
