"""TDX historical financial report source.

The TDX financial archive is an independent source for report-period EPS, BPS,
ROE, revenue, net profit and growth ratios. It does not provide an announcement
date; this adapter records a regulatory-deadline estimate and marks it as such.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import md5, sha256
from pathlib import Path
from typing import Any, Iterable
import tempfile
from zoneinfo import ZoneInfo

import requests

SHANGHAI = ZoneInfo('Asia/Shanghai')
FINANCIAL_URL = 'http://down.tdx.com.cn:8001/tdxfin/gpcw.txt'
DOWNLOAD_URL = 'http://down.tdx.com.cn:8001/tdxfin/{name}'
SOURCE = 'tdx'


class FinancialSourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class FinancialReport:
    record_id: str
    security_id: str
    code: str
    exchange: str
    report_date: str
    publish_date: str | None
    publish_date_estimate: str
    publish_date_source: str
    fiscal_period: str
    eps: float | None
    bps: float | None
    roe_pct: float | None
    revenue: float | None
    net_profit: float | None
    revenue_growth_pct: float | None
    profit_growth_pct: float | None
    debt_ratio_pct: float | None
    std: dict[str, float | None]
    source: str
    source_quality: str
    observed_at: str

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def exchange_for_code(code: str) -> str | None:
    text = str(code or '').strip()
    if len(text) != 6 or not text.isdigit():
        return None
    if text.startswith(('600', '601', '603', '605', '688', '689')):
        return 'SH'
    if text.startswith(('000', '001', '002', '003', '300', '301')):
        return 'SZ'
    if text.startswith('920'):
        return 'BJ'
    return None


def quarter_end_dates(today: date, count: int = 8) -> list[date]:
    if count < 1:
        raise ValueError('count must be positive')
    dates = []
    candidates = []
    for y in range(today.year, today.year - 3, -1):
        candidates.extend([date(y, 3, 31), date(y, 6, 30),
                           date(y, 9, 30), date(y, 12, 31)])
    for value in sorted(candidates, reverse=True):
        if value <= today:
            dates.append(value)
        if len(dates) >= count:
            break
    return dates


def publish_date_estimate(report_date: date) -> date:
    if (report_date.month, report_date.day) == (12, 31):
        return date(report_date.year + 1, 4, 30)
    if (report_date.month, report_date.day) == (3, 31):
        return report_date + timedelta(days=30)
    if (report_date.month, report_date.day) == (6, 30):
        return report_date + timedelta(days=62)
    if (report_date.month, report_date.day) == (9, 30):
        return report_date + timedelta(days=31)
    raise ValueError(f'not a quarter-end report date: {report_date}')


def fiscal_period(report_date: date) -> str:
    return {(3, 31): '一季报', (6, 30): '中报',
            (9, 30): '三季报', (12, 31): '年报'}.get(
                (report_date.month, report_date.day), '')


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float('inf'), float('-inf')):
        return None
    return result


def rows_from_frame(frame: Any, report_date: date, *, observed_at: str,
                    source: str = SOURCE) -> list[FinancialReport]:
    """Convert one parsed TDX financial frame to explicit report rows."""
    if frame is None or getattr(frame, 'empty', True):
        return []
    required = {'001', '004', '006', '183', '184', '210'}
    missing = required - set(frame.columns)
    if missing:
        raise FinancialSourceError(
            f'TDX financial frame missing columns: {sorted(missing)}')
    result = []
    publish_estimate = publish_date_estimate(report_date)
    for code, row in frame.iterrows():
        code_text = str(code).strip()
        exchange = exchange_for_code(code_text)
        if exchange is None:
            continue
        eps = _number(row.get('001'))
        bps = _number(row.get('004'))
        roe = _number(row.get('006'))
        revenue = _number(row.get('074'))
        if revenue is None:
            revenue = _number(row.get('230'))
        net_profit = _number(row.get('096'))
        if net_profit is None:
            net_profit = _number(row.get('232'))
        revenue_growth = _number(row.get('183'))
        profit_growth = _number(row.get('184'))
        debt_ratio = _number(row.get('210'))
        if all(value is None for value in
               (eps, bps, roe, revenue, net_profit, revenue_growth,
                profit_growth, debt_ratio)):
            continue
        security_id = f'{exchange}:{code_text}'
        record_id = sha256(
            f'{SOURCE}|{security_id}|{report_date.isoformat()}'.encode('utf-8')
        ).hexdigest()
        result.append(FinancialReport(
            record_id=record_id,
            security_id=security_id, code=code_text, exchange=exchange,
            report_date=report_date.isoformat(),
            publish_date=None,
            publish_date_estimate=publish_estimate.isoformat(),
            publish_date_source='regulatory_deadline_estimate',
            fiscal_period=fiscal_period(report_date),
            eps=eps, bps=bps, roe_pct=roe,
            revenue=revenue, net_profit=net_profit,
            revenue_growth_pct=revenue_growth,
            profit_growth_pct=profit_growth,
            debt_ratio_pct=debt_ratio,
            std={
                'total_operating_rev_yoy': revenue_growth,
                'net_profit_attr_parent_yoy': profit_growth,
                'debt_asset_ratio': debt_ratio,
            },
            source=source, source_quality='ok', observed_at=observed_at,
        ))
    return result


class TdxFinancialSource:
    name = SOURCE

    def __init__(self, *, timeout: float = 30.0, cache_dir: Path | None = None,
                 session: requests.Session | None = None):
        self.timeout = timeout
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.session = session or requests.Session()

    def file_list(self) -> list[dict[str, str]]:
        try:
            response = self.session.get(FINANCIAL_URL, timeout=self.timeout)
        except requests.RequestException as exc:
            raise FinancialSourceError(
                f'TDX financial file list failed: {type(exc).__name__}: {exc}') from exc
        if response.status_code != 200:
            raise FinancialSourceError(
                f'TDX financial file list HTTP {response.status_code}')
        rows = []
        for line in response.text.strip().splitlines():
            parts = [item.strip() for item in line.split(',')]
            if len(parts) != 3 or not parts[0].startswith('gpcw'):
                continue
            rows.append({'name': parts[0], 'md5': parts[1], 'size': parts[2]})
        if not rows:
            raise FinancialSourceError('TDX financial file list is empty')
        return rows

    def fetch_reports(self, *, report_dates: Iterable[date] | None = None,
                      count: int = 8) -> tuple[list[FinancialReport], list[dict[str, Any]]]:
        files = {item['name']: item for item in self.file_list()}
        if report_dates is None:
            report_dates = quarter_end_dates(datetime.now(SHANGHAI).date(), count)
        observed_at = datetime.now(timezone.utc).isoformat()
        reports: list[FinancialReport] = []
        receipts = []
        for report_date in sorted(set(report_dates)):
            name = f'gpcw{report_date.strftime("%Y%m%d")}.zip'
            entry = files.get(name)
            if entry is None:
                raise FinancialSourceError(f'TDX financial archive missing: {name}')
            payload = self._download(entry)
            frame = self._parse(name, payload)
            rows = rows_from_frame(frame, report_date, observed_at=observed_at)
            if not rows:
                raise FinancialSourceError(f'TDX financial archive has no usable rows: {name}')
            reports.extend(rows)
            receipts.append({
                'name': name, 'md5': entry['md5'], 'size': int(entry['size']),
                'downloaded_bytes': len(payload), 'rows': len(rows),
                'report_date': report_date.isoformat(),
            })
        if not reports:
            raise FinancialSourceError('no financial reports collected')
        return reports, receipts

    def _download(self, entry: dict[str, str]) -> bytes:
        name = entry['name']
        expected_size = int(entry.get('size') or 0)
        if self.cache_dir is not None:
            cached = self.cache_dir / name
            if cached.exists():
                content = cached.read_bytes()
                if (md5(content).hexdigest() == entry.get('md5')
                        and (not expected_size or len(content) == expected_size)):
                    return content
        try:
            response = self.session.get(DOWNLOAD_URL.format(name=name),
                                        timeout=self.timeout)
        except requests.RequestException as exc:
            raise FinancialSourceError(
                f'TDX financial download failed for {name}: '
                f'{type(exc).__name__}: {exc}') from exc
        if response.status_code != 200:
            raise FinancialSourceError(
                f'TDX financial download HTTP {response.status_code} for {name}')
        content = response.content
        if expected_size and len(content) != expected_size:
            raise FinancialSourceError(
                f'TDX financial size mismatch for {name}: '
                f'{len(content)} != {expected_size}')
        actual_md5 = md5(content).hexdigest()
        if entry.get('md5') and actual_md5 != entry['md5']:
            raise FinancialSourceError(
                f'TDX financial md5 mismatch for {name}: '
                f'{actual_md5} != {entry["md5"]}')
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / name).write_bytes(content)
        return content

    @staticmethod
    def _parse(name: str, content: bytes):
        from QUANTAXIS.QAFetch.QAfinancial import QAHistoryFinancialReader
        with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as stream:
            stream.write(content)
            path = Path(stream.name)
        try:
            return QAHistoryFinancialReader().get_df(str(path))
        finally:
            path.unlink(missing_ok=True)


def collect_financial_reports(*, report_dates: Iterable[date] | None = None,
                              count: int = 8, timeout: float = 30.0,
                              cache_dir: Path | None = None
                              ) -> tuple[list[FinancialReport], list[dict[str, Any]]]:
    return TdxFinancialSource(timeout=timeout, cache_dir=cache_dir).fetch_reports(
        report_dates=report_dates, count=count)
