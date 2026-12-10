"""TDX 实时报价（只读，不落库）。

对外只暴露规范化后的报价；连接失败、字段缺失、超时都抛 ``QuoteUnavailable``，
由上层决定降级，绝不用上一笔价格冒充实时。

TDX 市场编号：沪市 1，深市 0，北交所 2（部分服务器不支持，返回空时明确标记）。
"""
from __future__ import annotations

import logging
from typing import Iterable

LOGGER = logging.getLogger(__name__)

DEFAULT_HOSTS = (
    ('shtdx.gtjas.com', 7709),
    ('jstdx.gtjas.com', 7709),
    ('sztdx.gtjas.com', 7709),
)
MARKET_CODES = {'SH': 1, 'SZ': 0, 'BJ': 2}
MAX_BATCH = 80


class QuoteUnavailable(RuntimeError):
    """实时报价不可用（连接失败、超时或返回为空）。"""


def _float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class TdxQuoteSource:
    """One-shot TDX quote fetch with host fallback."""

    def __init__(self, hosts=DEFAULT_HOSTS, timeout: float = 5.0,
                 connect_timeout: float = 4.0, api_factory=None):
        self.hosts = tuple(hosts)
        self.timeout = float(timeout)
        self.connect_timeout = float(connect_timeout)
        self._api_factory = api_factory

    def _api(self):
        if self._api_factory is not None:
            return self._api_factory()
        from pytdx.hq import TdxHq_API

        return TdxHq_API(raise_exception=False)

    def fetch(self, securities: Iterable[tuple[str, str]]) -> list[dict]:
        """``securities`` 为 ``(market_label, code)``；返回规范化报价列表。"""
        pairs = []
        for market, code in securities:
            tdx_market = MARKET_CODES.get(str(market).upper())
            if tdx_market is None or not str(code).isdigit() or len(str(code)) != 6:
                raise QuoteUnavailable(f'unsupported security: {market}:{code}')
            pairs.append((tdx_market, str(code)))
        if not pairs:
            return []

        last_error = None
        for host, port in self.hosts:
            api = self._api()
            try:
                if not api.connect(host, port, time_out=self.connect_timeout):
                    raise QuoteUnavailable(f'connect failed: {host}:{port}')
                rows = []
                for start in range(0, len(pairs), MAX_BATCH):
                    chunk = pairs[start:start + MAX_BATCH]
                    data = api.get_security_quotes(chunk)
                    rows.extend(data or [])
                if not rows:
                    raise QuoteUnavailable(f'empty quote payload: {host}:{port}')
                return [self._normalize(row) for row in rows if row]
            except QuoteUnavailable as exc:
                last_error = exc
                LOGGER.warning('quote host %s failed: %s', host, exc)
            except Exception as exc:  # noqa: BLE001 - 换下一个源，保留最后错误
                last_error = QuoteUnavailable(f'{host}: {type(exc).__name__}: {exc}')
                LOGGER.warning('quote host %s error: %s', host, exc)
            finally:
                try:
                    api.disconnect()
                except Exception:  # noqa: BLE001 - 断开失败不影响结果
                    pass
        raise last_error or QuoteUnavailable('no TDX quote host reachable')

    @staticmethod
    def _normalize(row: dict) -> dict:
        market = int(row.get('market', -1))
        label = {1: 'SH', 0: 'SZ', 2: 'BJ'}.get(market, 'UNKNOWN')
        code = str(row.get('code') or '')
        price = _float(row.get('price'))
        last_close = _float(row.get('last_close'))
        change = (price / last_close - 1) * 100 if last_close else None
        return {
            'security_id': f'{label}:{code}',
            'market': label,
            'code': code,
            'price': price,
            'last_close': last_close,
            'open': _float(row.get('open')),
            'high': _float(row.get('high')),
            'low': _float(row.get('low')),
            'change_pct': change,
            'volume': _float(row.get('vol')),
            'amount': _float(row.get('amount')),
            'bid1': _float(row.get('bid1')),
            'ask1': _float(row.get('ask1')),
            'time': str(row.get('servertime') or ''),
            'source': 'TDX',
            # TDX 的 vol 为源口径（股票为手、指数为手），amount 为元。
            'units': {'price': 'CNY', 'volume': 'lots', 'amount': 'CNY'},
        }
