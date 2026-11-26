"""阶段历史：按证券本地记录每日阶段，供“阶段变化”展示。

只写本地 JSON（默认 ``~/.local/share/quantaxis-local/chanvpa_phase``），
不写 MongoDB；损坏文件忽略，不影响分析。
"""
from __future__ import annotations

import json
import os
import pathlib
from datetime import date
from typing import Any, Optional

__all__ = ["PhaseStore"]

DEFAULT_DIR = pathlib.Path.home() / ".local/share/quantaxis-local/chanvpa_phase"
KEEP_ENTRIES = 120


class PhaseStore:
    def __init__(self, directory: pathlib.Path | str | None = None) -> None:
        env = os.environ.get("QA_CHANVPA_PHASE_DIR")
        self.directory = pathlib.Path(directory or env or DEFAULT_DIR)

    def _path(self, security_id: str) -> pathlib.Path:
        safe = security_id.replace(":", "_")
        return self.directory / f"{safe}.json"

    def _load(self, security_id: str) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self._path(security_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        entries = payload.get("entries") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return []
        cleaned = []
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get("as_of"), str):
                continue
            cleaned.append(item)
        cleaned.sort(key=lambda item: item["as_of"])
        return cleaned

    def previous(self, security_id: str, as_of: date) -> Optional[dict[str, Any]]:
        target = as_of.isoformat()
        earlier = [item for item in self._load(security_id) if item["as_of"] < target]
        return earlier[-1] if earlier else None

    def record(self, security_id: str, as_of: date, payload: dict[str, Any]) -> None:
        entries = [item for item in self._load(security_id) if item["as_of"] != as_of.isoformat()]
        entries.append({**payload, "as_of": as_of.isoformat()})
        entries.sort(key=lambda item: item["as_of"])
        entries = entries[-KEEP_ENTRIES:]
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self._path(security_id)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(
                {"security_id": security_id, "entries": entries}, ensure_ascii=False),
                encoding="utf-8")
            os.replace(temp, path)
        except OSError:
            pass
