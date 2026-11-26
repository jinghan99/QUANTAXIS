"""已确认信号簿（本地 JSON）：防止滚动窗口重算导致确认信号消失。

只写本地文件（默认 ``~/.local/share/quantaxis-local/chanvpa_signals``），
不写 MongoDB；损坏文件忽略。
"""
from __future__ import annotations

import json
import os
import pathlib
from datetime import date
from typing import Any, Optional

__all__ = ["SignalStore"]

DEFAULT_DIR = pathlib.Path.home() / ".local/share/quantaxis-local/chanvpa_signals"
KEEP_ENTRIES = 500
#: 信号 schema 版本；引擎口径变化时递增，旧簿自动失效。
SIGNAL_SCHEMA_VERSION = 3


class SignalStore:
    def __init__(self, directory: pathlib.Path | str | None = None) -> None:
        env = os.environ.get("QA_CHANVPA_SIGNAL_DIR")
        self.directory = pathlib.Path(directory or env or DEFAULT_DIR)

    def _path(self, security_id: str) -> pathlib.Path:
        return self.directory / f"{security_id.replace(':', '_')}.json"

    def load(self, security_id: str) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self._path(security_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(payload, dict) or payload.get("schema_version") != SIGNAL_SCHEMA_VERSION:
            return []
        entries = payload.get("signals") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return []
        return [item for item in entries
                if isinstance(item, dict) and item.get("uid") and item.get("dt_confirm")]

    def record(self, security_id: str, signals: list[dict[str, Any]]) -> None:
        entries = {item["uid"]: item for item in self.load(security_id)}
        for item in signals:
            if not item.get("uid") or not item.get("dt_confirm"):
                continue
            entries[item["uid"]] = item
        ordered = sorted(entries.values(), key=lambda item: item["dt_confirm"])[-KEEP_ENTRIES:]
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self._path(security_id)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(
                {"security_id": security_id, "schema_version": SIGNAL_SCHEMA_VERSION,
                 "signals": ordered}, ensure_ascii=False),
                encoding="utf-8")
            os.replace(temp, path)
        except (OSError, TypeError, ValueError):
            pass

    @staticmethod
    def within_window(entries: list[dict[str, Any]], start: date,
                      as_of: date) -> list[dict[str, Any]]:
        result = []
        for item in entries:
            try:
                day = date.fromisoformat(str(item["dt_confirm"])[:10])
            except ValueError:
                continue
            if start <= day <= as_of:
                result.append(item)
        return result
