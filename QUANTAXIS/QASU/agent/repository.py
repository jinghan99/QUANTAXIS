"""AI 研究助手的写入边界：配置、运行、消息与工具调用审计。

只写 ``agent_settings`` / ``agent_runs`` / ``agent_messages`` /
``agent_tool_calls`` 四个集合；行情、账户、持仓与订单集合保持只读。
"""

from __future__ import annotations

from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import PyMongoError

DEFAULT_DATABASE = "quantaxis"
SETTINGS = "agent_settings"
RUNS = "agent_runs"
MESSAGES = "agent_messages"
TOOL_CALLS = "agent_tool_calls"
AGENT_COLLECTIONS = (SETTINGS, RUNS, MESSAGES, TOOL_CALLS)


class AgentRepositoryError(RuntimeError):
    """持久化失败（映射为 HTTP 503）。"""


def _now() -> str:
    from QUANTAXIS.QAAgent.contracts import now_iso
    return now_iso()


def _limit(value: Any, default: int = 50) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(number, 200))


class AgentRepository:
    def __init__(self, database: Any, environment: str | None = None):
        if getattr(database, "name", None) != DEFAULT_DATABASE:
            raise ValueError("configured quantaxis database required")
        self.db = database
        from QUANTAXIS.QAUtil.runtime_env import resolve_environment

        self.environment = resolve_environment(environment)
        self.settings_collection = database[SETTINGS]
        self.runs = database[RUNS]
        self.messages_collection = database[MESSAGES]
        self.tool_calls_collection = database[TOOL_CALLS]

    # ------------------------------------------------------------------ schema
    def initialize(self) -> None:
        """幂等 DDL，仅在策略适配器挂载时调用；不触碰行情集合。"""
        try:
            self.settings_collection.create_index(
                [("environment", 1)], unique=True, name="agent_settings_environment")
            self.runs.create_index(
                [("environment", 1), ("created_at", DESCENDING)],
                name="agent_runs_environment_created")
            self.runs.create_index(
                [("environment", 1), ("status", 1)],
                name="agent_runs_environment_status")
            self.messages_collection.create_index(
                [("run_id", 1), ("seq", 1)], unique=True, name="agent_messages_run_seq")
            self.tool_calls_collection.create_index(
                [("run_id", 1), ("seq", 1)], unique=True, name="agent_tool_calls_run_seq")
        except PyMongoError as exc:  # pragma: no cover - depends on live server
            raise AgentRepositoryError(f"初始化 Agent 集合索引失败：{exc}") from exc

    # ---------------------------------------------------------------- settings
    def settings(self) -> dict[str, Any] | None:
        try:
            document = self.settings_collection.find_one(
                {"environment": self.environment}, max_time_ms=15000)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取模型配置失败：{exc}") from exc
        return document

    def save_settings(self, document: dict[str, Any], *, updated_by: str = "user") -> dict[str, Any]:
        timestamp = _now()
        try:
            saved = self.settings_collection.find_one_and_update(
                {"environment": self.environment},
                {
                    "$set": {
                        "environment": self.environment,
                        "active": document["active"],
                        "providers": document["providers"],
                        "updated_at": timestamp,
                        "updated_by": updated_by,
                    },
                    "$inc": {"config_version": 1},
                    "$setOnInsert": {"created_at": timestamp},
                },
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
        except PyMongoError as exc:
            raise AgentRepositoryError(f"保存模型配置失败：{exc}") from exc
        return saved or {}

    # -------------------------------------------------------------------- runs
    def start_run(self, document: dict[str, Any]) -> None:
        payload = dict(document)
        payload["_id"] = payload["run_id"]
        payload["environment"] = self.environment
        try:
            self.runs.insert_one(payload)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"创建运行记录失败：{exc}") from exc

    def append_messages(self, run_id: str, messages: list[dict[str, Any]]) -> None:
        if not messages:
            return
        documents = []
        for offset, message in enumerate(messages):
            record = dict(message)
            record["run_id"] = run_id
            record["environment"] = self.environment
            record["seq"] = offset
            record.setdefault("created_at", _now())
            documents.append(record)
        try:
            self.messages_collection.insert_many(documents, ordered=True)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"写入会话消息失败：{exc}") from exc

    def record_tool_calls(self, run_id: str, calls: list[dict[str, Any]]) -> None:
        if not calls:
            return
        documents = []
        for offset, call in enumerate(calls):
            record = dict(call)
            record["run_id"] = run_id
            record["environment"] = self.environment
            record["seq"] = offset
            record.setdefault("created_at", _now())
            documents.append(record)
        try:
            self.tool_calls_collection.insert_many(documents, ordered=True)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"写入工具调用记录失败：{exc}") from exc

    def finish_run(self, run_id: str, status: str, **fields: Any) -> None:
        update = {"$set": {"status": status, "finished_at": _now(), **fields}}
        try:
            self.runs.update_one({"_id": run_id}, update)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"更新运行状态失败：{exc}") from exc

    def list_runs(self, limit: Any = 50) -> list[dict[str, Any]]:
        projection = {
            "_id": 0, "run_id": 1, "question": 1, "status": 1, "as_of": 1,
            "created_at": 1, "finished_at": 1, "model": 1, "citations": 1,
            "tool_count": 1, "latency_ms": 1,
        }
        try:
            cursor = (self.runs.find({"environment": self.environment}, projection,
                                     max_time_ms=15000)
                      .sort("created_at", DESCENDING).limit(_limit(limit)))
            return list(cursor)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取运行记录失败：{exc}") from exc

    def latest_advice(self, security_id: str, target_run_id: str, advice_hash: str,
                      config_version: int) -> dict[str, Any] | None:
        """读取可复用的建议解读；只缓存成功的解读。"""
        try:
            return self.runs.find_one(
                {"environment": self.environment, "kind": "funnel_advice",
                 "security": security_id, "target_run_id": target_run_id,
                 "advice_hash": advice_hash, "status": "completed",
                 "model.config_version": config_version},
                {"_id": 0}, sort=[("created_at", -1)], max_time_ms=15000)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取建议解读缓存失败：{exc}") from exc

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        try:
            document = self.runs.find_one(
                {"_id": run_id, "environment": self.environment}, max_time_ms=15000)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取运行详情失败：{exc}") from exc
        if document:
            document.pop("_id", None)
        return document

    def messages(self, run_id: str) -> list[dict[str, Any]]:
        try:
            cursor = (self.messages_collection.find(
                {"run_id": run_id, "environment": self.environment}, {"_id": 0},
                max_time_ms=15000).sort("seq", 1).limit(200))
            return list(cursor)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取会话消息失败：{exc}") from exc

    def tool_calls(self, run_id: str) -> list[dict[str, Any]]:
        try:
            cursor = (self.tool_calls_collection.find(
                {"run_id": run_id, "environment": self.environment}, {"_id": 0},
                max_time_ms=15000).sort("seq", 1).limit(200))
            return list(cursor)
        except PyMongoError as exc:
            raise AgentRepositoryError(f"读取工具调用失败：{exc}") from exc
