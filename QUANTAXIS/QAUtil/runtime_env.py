"""运行环境的单一来源。

启动入口（run/start_backend.py）通过 ``set_environment`` 写入 ``QUANTAXIS_ENV``；
业务代码只读取 ``current_environment``。未设置时直接报错，不回落到 dev，
避免 prod 进程把数据读写到 dev 环境。
"""
from __future__ import annotations

import os

ENV_VAR = 'QUANTAXIS_ENV'
ENVIRONMENTS = ('dev', 'prod')


def set_environment(environment: str) -> str:
    value = (environment or '').strip()
    if value not in ENVIRONMENTS:
        raise ValueError(f'environment must be one of {ENVIRONMENTS}: {environment!r}')
    os.environ[ENV_VAR] = value
    return value


def current_environment() -> str:
    value = (os.environ.get(ENV_VAR) or '').strip()
    if value not in ENVIRONMENTS:
        raise RuntimeError(f'{ENV_VAR} 未设置或无效（{value!r}）；须由启动入口设置为 {ENVIRONMENTS}')
    return value


def resolve_environment(value: str | None) -> str:
    """显式传入优先；未传入时读 QUANTAXIS_ENV，绝不回落硬编码 dev。"""
    if value is not None and str(value).strip():
        return str(value).strip()
    return current_environment()
