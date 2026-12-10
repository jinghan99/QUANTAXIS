"""MongoDB 连接配置解析（读取侧统一入口）。

进程启动时 ``run/_bootstrap.configure_backend()`` 会校验部署契约并把最终 URI
写入 ``MONGODB_URI``；读侧模块不应再自行猜测配置位置。这里的解析顺序与启动器
保持一致，避免同一次运行里出现两套数据源：

1. 显式传入的 ``uri``；
2. ``QA_DATABASE_CONFIG`` 指向的 JSON 文件；
3. ``MONGODB_URI`` 环境变量（启动器已完成校验）；
4. ``QA_RUNTIME_DIR`` 或 ``~/.local/share/quantaxis-local/database.json``。

全部缺失时抛出 ``RuntimeError`` 并列出查找过的位置，绝不回退到 localhost。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit


DEFAULT_DATABASE = 'quantaxis'
DEFAULT_RUNTIME_DIR_NAME = 'quantaxis-local'
CONFIG_FILENAME = 'database.json'


class MongoConfig(NamedTuple):
    """解析结果：连接串与数据库名。"""

    uri: str
    database: str = DEFAULT_DATABASE
    source: str = ''

    @property
    def server(self) -> str:
        """``host:port``，用于日志与就绪检查，不含凭据。"""
        parsed = urlsplit(self.uri)
        return f'{parsed.hostname}:{parsed.port}' if parsed.port else str(parsed.hostname)


def runtime_directory() -> Path:
    """运行时目录：``QA_RUNTIME_DIR`` 优先，否则用户目录下的默认位置。"""
    configured = os.getenv('QA_RUNTIME_DIR')
    if configured:
        return Path(configured).expanduser()
    return Path.home() / '.local' / 'share' / DEFAULT_RUNTIME_DIR_NAME


def _read_config_file(path: Path) -> MongoConfig:
    payload = json.loads(path.read_text(encoding='utf-8'))
    uri = payload.get('uri')
    if not isinstance(uri, str) or not uri.strip():
        raise ValueError(f'MongoDB 配置文件缺少非空 uri: {path}')
    database = payload.get('database') or DEFAULT_DATABASE
    return MongoConfig(uri=uri.strip(), database=str(database), source=str(path))


def resolve_mongo_config(uri: str | None = None) -> MongoConfig:
    """按文档顺序解析 MongoDB 配置；找不到时明确失败。"""
    searched: list[str] = []
    if uri:
        return MongoConfig(uri=uri, database=DEFAULT_DATABASE, source='argument')

    configured_file = os.getenv('QA_DATABASE_CONFIG')
    if configured_file:
        path = Path(configured_file).expanduser()
        searched.append(str(path))
        if path.is_file():
            return _read_config_file(path)

    env_uri = os.getenv('MONGODB_URI')
    if env_uri:
        return MongoConfig(uri=env_uri.strip(), database=DEFAULT_DATABASE,
                           source='MONGODB_URI')

    path = runtime_directory() / CONFIG_FILENAME
    searched.append(str(path))
    if path.is_file():
        return _read_config_file(path)

    raise RuntimeError(
        'MongoDB 配置缺失；已查找：' + '、'.join(searched) +
        '。请用 --database-config、QA_DATABASE_CONFIG 或 MONGODB_URI 指定，'
        '不会回退到 localhost。')


def resolve_mongo_uri(uri: str | None = None) -> str:
    """只要连接串时的便捷入口。"""
    return resolve_mongo_config(uri).uri
