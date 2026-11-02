"""Explicit startup configuration shared by Windows, Linux and containers."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def runtime_directory() -> Path:
    configured = os.getenv('QA_RUNTIME_DIR')
    if configured:
        return Path(configured).expanduser()
    if os.name == 'nt':
        local_app_data = os.getenv('LOCALAPPDATA')
        if not local_app_data:
            raise RuntimeError('LOCALAPPDATA is missing; set QA_RUNTIME_DIR explicitly.')
        return Path(local_app_data) / 'quantaxis-local'
    return Path.home() / '.local/share/quantaxis-local'


def validate_port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError('Port must be between 1 and 65535.')
    return port


def load_database_uri(config_file: Path | None = None) -> str:
    """Require the configured authenticated server; never infer localhost."""
    configured_file = os.getenv('QA_DATABASE_CONFIG')
    if config_file is not None or configured_file:
        path = config_file if config_file is not None else Path(configured_file)
        uri = json.loads(path.read_text(encoding='utf-8')).get('uri')
    elif os.getenv('MONGODB_URI'):
        uri = os.environ['MONGODB_URI']
    else:
        path = runtime_directory() / 'database.json'
        if not path.is_file():
            raise RuntimeError(f'MongoDB configuration missing: {path}. Supply --database-config or MONGODB_URI.')
        uri = json.loads(path.read_text(encoding='utf-8')).get('uri')
    if not isinstance(uri, str) or not uri:
        raise ValueError('MongoDB configuration must contain a nonempty uri.')
    parsed = urlsplit(uri)
    if parsed.scheme != 'mongodb' or parsed.hostname != '192.168.1.35' or parsed.port != 27017:
        raise ValueError('This project requires MongoDB at 192.168.1.35:27017.')
    if not parsed.username or not parsed.password:
        raise ValueError('MongoDB username and password are required.')
    if parse_qs(parsed.query).get('authSource') != ['admin']:
        raise ValueError('MongoDB authSource must be admin.')
    return uri


def configure_backend(profile: str, config_file: Path | None = None) -> None:
    if profile not in ('dev', 'prod'):
        raise ValueError('Environment must be dev or prod.')
    uri = load_database_uri(config_file)
    os.environ['MONGODB_URI'] = uri
    os.environ['MONGODB'] = uri
    os.environ['QUANTAXIS_ENV'] = profile
    os.environ['QA_SCHEDULER_COLLECTION'] = 'jobs_' + profile
    os.environ.setdefault('TZ', 'Asia/Shanghai')
    # qaenv 0.0.4 otherwise prefixes an already complete URI a second time.
    import qaenv
    qaenv.mongo_ip = uri
    qaenv.mongo_uri = uri
    qaenv.mongo_port = 27017


def configure_console() -> None:
    if os.name == 'nt':
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8')
