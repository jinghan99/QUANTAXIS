"""Tencent daily benchmark source for the funnel index baseline."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import requests


class BenchmarkSourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class BenchmarkBar:
    benchmark_id: str
    bar_time: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    amount: float | None
    source: str
    observed_at: str

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class TencentBenchmarkSource:
    name = 'tencent'
    endpoint = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
    SYMBOLS = {'tencent:sh_comp': 'sh000001'}

    def __init__(self, *, timeout: float = 15.0, proxy: str | None = None,
                 session: requests.Session | None = None):
        self.timeout = timeout
        self.proxy = proxy
        self.session = session or requests.Session()

    def fetch(self, benchmark_id: str, *, start: date | str, end: date | str,
              limit: int = 640) -> list[BenchmarkBar]:
        symbol = self.SYMBOLS.get(benchmark_id)
        if symbol is None:
            raise BenchmarkSourceError(f'unsupported benchmark: {benchmark_id}')
        start_text = start.isoformat() if isinstance(start, date) else str(start)
        end_text = end.isoformat() if isinstance(end, date) else str(end)
        if start_text > end_text:
            raise BenchmarkSourceError('start must be <= end')
        observed = datetime.now(timezone.utc).isoformat()
        params = {'param': f'{symbol},day,{start_text},{end_text},{int(limit)},qfq'}
        try:
            response = self.session.get(
                self.endpoint, params=params, timeout=self.timeout,
                headers={'User-Agent': 'Mozilla/5.0',
                         'Referer': 'https://gu.qq.com/'},
                proxies=({'http': self.proxy, 'https': self.proxy}
                         if self.proxy else None),
            )
        except requests.RequestException as exc:
            raise BenchmarkSourceError(
                f'tencent benchmark request failed: {type(exc).__name__}: {exc}') from exc
        if response.status_code != 200:
            raise BenchmarkSourceError(f'tencent benchmark HTTP {response.status_code}')
        try:
            payload = response.json()
        except ValueError as exc:
            raise BenchmarkSourceError('tencent benchmark returned non-JSON') from exc
        if payload.get('code') != 0:
            raise BenchmarkSourceError(
                f"tencent benchmark error code {payload.get('code')}: {payload.get('msg')}")
        rows = (payload.get('data') or {}).get(symbol, {}).get('day')
        if not isinstance(rows, list) or not rows:
            raise BenchmarkSourceError('tencent benchmark returned no day rows')
        result = []
        seen = set()
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                raise BenchmarkSourceError('tencent benchmark row shape mismatch')
            day = str(row[0])[:10]
            if not start_text <= day <= end_text:
                continue
            if day in seen:
                raise BenchmarkSourceError(f'duplicate benchmark date: {day}')
            seen.add(day)
            try:
                open_, close, high, low = (float(row[i]) for i in range(1, 5))
                volume = float(row[5])
            except (TypeError, ValueError) as exc:
                raise BenchmarkSourceError(
                    f'nonnumeric benchmark row: {row!r}') from exc
            if min(open_, close, high, low) <= 0 or high < max(open_, close, low) \
                    or low > min(open_, close, high) or volume < 0:
                raise BenchmarkSourceError(f'invalid benchmark OHLC/volume: {row!r}')
            result.append(BenchmarkBar(
                benchmark_id=benchmark_id, bar_time=day,
                open=open_, high=high, low=low, close=close,
                volume=volume, amount=None, source=self.name,
                observed_at=observed,
            ))
        if not result:
            raise BenchmarkSourceError('no benchmark rows in requested window')
        result.sort(key=lambda item: item.bar_time)
        if result[-1].bar_time != end_text:
            raise BenchmarkSourceError(
                f'benchmark does not end at requested date: {result[-1].bar_time} != {end_text}')
        return result


def collect_benchmark(benchmark_id: str = 'tencent:sh_comp', *, start: date | str,
                      end: date | str, limit: int = 640, timeout: float = 15.0,
                      proxy: str | None = None) -> list[BenchmarkBar]:
    return TencentBenchmarkSource(timeout=timeout, proxy=proxy).fetch(
        benchmark_id, start=start, end=end, limit=limit)
