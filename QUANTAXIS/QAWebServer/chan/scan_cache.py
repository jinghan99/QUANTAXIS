"""扫描结果落盘缓存（按 ``as_of`` 存一份，新交易日自动失效）。

为什么
------
全市场扫描约 10–20 分钟，而内存 TTL 只有 15 分钟：页面稍后再打开就会重扫。
这里把**完整扫描结果**按 ``(as_of, 参数, 范围)`` 落盘，当天（同一 ``as_of``）直接读取，
只有出现新的完整交易日才重新扫描。

口径
----
- 目录默认 ``~/.local/share/quantaxis-local/chan_scan``，可用 ``QA_CHAN_SCAN_CACHE_DIR`` 覆盖；
- 文件名 = key 的 sha256；内容 = JSON（``key`` / ``as_of`` / ``generated_at`` / ``payload``）；
- 写入使用临时文件 + ``os.replace``，避免读到半截 JSON；
- 只缓存 ``available``/``degraded``；``failed``/``warming`` 不落盘；
- 读取时校验 ``as_of`` 与 key，防止跨日/跨参数复用；损坏文件忽略并清理；
- 保留最近 ``keep_days`` 天的文件，避免无限增长。
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time
from datetime import date, datetime
from typing import Optional, Tuple

__all__ = ["ScanDiskCache", "DEFAULT_CACHE_DIR"]

DEFAULT_CACHE_DIR = pathlib.Path.home() / ".local/share/quantaxis-local/chan_scan"
ENV_DIR = "QA_CHAN_SCAN_CACHE_DIR"


class ScanDiskCache:
    def __init__(self, directory: Optional[pathlib.Path | str] = None, keep_days: int = 30):
        env = os.environ.get(ENV_DIR)
        self.directory = pathlib.Path(directory or env or DEFAULT_CACHE_DIR)
        self.keep_days = max(1, int(keep_days))

    # ------------------------------------------------------------------
    def _path(self, key: Tuple) -> pathlib.Path:
        raw = json.dumps(list(key), ensure_ascii=False, default=str)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.json"

    def get(self, key: Tuple, as_of: Optional[str]) -> Optional[dict]:
        """命中返回 payload（dict），否则 ``None``。"""
        if not as_of:
            return None
        path = self._path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if data.get("as_of") != as_of:
            return None
        if list(data.get("key") or []) != list(key):
            return None
        payload = data.get("payload")
        return payload if isinstance(payload, dict) else None

    def set(self, key: Tuple, as_of: str, payload: dict) -> bool:
        """原子写入；失败返回 False（不影响主流程）。"""
        if payload.get("status") not in ("available", "degraded"):
            return False
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        body = {
            "key": list(key),
            "as_of": as_of,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "payload": payload,
        }
        try:
            tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False
        self.prune()
        return True

    # ------------------------------------------------------------------
    def prune(self) -> int:
        """删除超过 ``keep_days`` 的文件，返回删除数量。"""
        if not self.directory.exists():
            return 0
        cutoff = time.time() - self.keep_days * 86400
        removed = 0
        for path in self.directory.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def clear(self) -> int:
        removed = 0
        if not self.directory.exists():
            return 0
        for path in self.directory.glob("*.json"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        return removed

    def files_for(self, as_of: str) -> int:
        """调试用：统计某交易日的缓存文件数。"""
        if not self.directory.exists():
            return 0
        count = 0
        for path in self.directory.glob("*.json"):
            try:
                if json.loads(path.read_text(encoding="utf-8")).get("as_of") == as_of:
                    count += 1
            except (OSError, ValueError):
                continue
        return count
