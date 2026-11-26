"""Read-only source PostgreSQL snapshot reader for funnel research inputs.

This module owns source connection and raw row reads only. It does not build
strategy contracts, run scoring, write databases or start services.

The source database is the upstream ``thousand-stock-strategies`` PostgreSQL
snapshot. It is an explicit research source, not a fallback for QUANTAXIS
MongoDB. Credentials are supplied by the caller (CLI argument or environment).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Sequence

try:
    import psycopg2
except ImportError:  # optional research dependency
    psycopg2 = None


class SourcePgError(RuntimeError):
    """Source snapshot is unavailable, incomplete or internally inconsistent."""


@dataclass(frozen=True)
class SourcePgConfig:
    dsn: str | None = None
    host: str | None = None
    port: int = 15432
    user: str | None = None
    password: str | None = None
    dbname: str = 'stock'
    connect_timeout: int = 10


def connect(config: SourcePgConfig):
    if psycopg2 is None:
        raise SourcePgError('psycopg2-binary is required for the source PostgreSQL adapter')
    try:
        if config.dsn:
            conn = psycopg2.connect(config.dsn, connect_timeout=config.connect_timeout)
        else:
            conn = psycopg2.connect(host=config.host, port=config.port, user=config.user,
                                    password=config.password, dbname=config.dbname,
                                    connect_timeout=config.connect_timeout)
    except Exception as exc:
        raise SourcePgError(f'source PostgreSQL connection failed: {type(exc).__name__}: {exc}') from exc
    conn.set_session(readonly=True, autocommit=True)
    return conn


def as_date(value: Any) -> date | None:
    if value in (None, ''):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def limit_ratio(code: str, name: str = '') -> float:
    """A-share daily price-limit ratio; research convention, not exchange data."""
    text = str(name or '').upper()
    if 'ST' in text:
        return 0.05
    code = str(code or '')
    if code.startswith(('300', '301', '688', '689')):
        return 0.20
    if code.startswith('920'):
        return 0.30
    return 0.10


def ttm_eps(reports: Sequence[dict[str, Any]]) -> tuple[float | None, dict[str, Any] | None]:
    """Compute TTM EPS from official cumulative reports.

    Priority:
    1. annual report: use annual EPS;
    2. Q1/H1/Q3: prior annual + current cumulative - prior same-period cumulative;
    3. missing prior same-period: prior annual;
    4. missing annual: annualize the latest cumulative EPS.
    """
    if not reports:
        return None, None
    latest = reports[0]
    latest_date = as_date(latest.get('report_date'))
    if latest_date is None:
        return None, None
    eps = float(latest.get('eps') or 0.0)
    if latest_date.month == 12:
        return eps, latest
    prev_year = latest_date.year - 1
    annual = next((r for r in reports
                   if as_date(r.get('report_date')) and as_date(r['report_date']).year == prev_year
                   and as_date(r['report_date']).month == 12), None)
    same = next((r for r in reports
                 if as_date(r.get('report_date')) and as_date(r['report_date']).year == prev_year
                 and as_date(r['report_date']).month == latest_date.month), None)
    if annual and same:
        return eps + float(annual.get('eps') or 0.0) - float(same.get('eps') or 0.0), latest
    if annual:
        return float(annual.get('eps') or 0.0), latest
    factor = {3: 4.0, 6: 2.0, 9: 4.0 / 3.0}.get(latest_date.month, 1.0)
    return eps * factor, latest


class SourcePgReader:
    """Bounded, read-only reads from the upstream research snapshot."""

    source_name = 'source_pg'
    BAR_COLUMNS = ('security_id, code, exchange, dt, open, high, low, close, vol, amount')

    def __init__(self, config: SourcePgConfig):
        self.config = config
        self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            self._conn = connect(self.config)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _fe(self, sql: str, params: Iterable[Any] = ()) -> list[tuple]:
        with self.conn.cursor() as cur:
            cur.execute("set statement_timeout='30000ms'")
            cur.execute(sql, tuple(params))
            return cur.fetchall()

    def latest_membership_date(self, as_of: date) -> date:
        row = self._fe(
            "select max(as_of_date) from strategy.board_membership_snapshot where as_of_date <= %s",
            (as_of.isoformat(),),
        )
        value = as_date(row[0][0]) if row else None
        if value is None:
            raise SourcePgError('no board membership snapshot at or before as_of')
        return value

    def preflight(self, as_of: date) -> dict[str, Any]:
        day = as_of.isoformat()
        membership_date = self.latest_membership_date(as_of)
        next_day = (as_of + timedelta(days=1)).isoformat()
        components = []
        missing = []
        checks = (
            ('raw_bars', "select count(*) from (select 1 from market.klines_1d_2026 where dt >= %s and dt < %s limit 1) t", (day, next_day), True),
            ('qfq_bars', "select count(*) from (select 1 from market.klines_1d_qfq_2026 where dt=%s limit 1) t", (day,), True),
            ('board_membership', "select count(*) from strategy.board_membership_snapshot where as_of_date=%s",
             (membership_date.isoformat(),), True),
            ('board_scores', "select count(*) from strategy.board_daily_scores where trade_date=%s",
             (day,), False),
            ('benchmark', "select count(*) from market.external_benchmark_klines where benchmark_id='tencent:sh_comp' and bar_time<=%s",
             (day,), True),
            ('financial_reports', "select count(*) from market.external_stock_financial_metrics where security_id='SH:600000' and report_date<=%s and coalesce(publish_date,'')<>'' and publish_date<=%s",
             (day, day), True),
        )
        for name, sql, params, required in checks:
            try:
                count = int(self._fe(sql, params)[0][0])
            except Exception as exc:
                components.append({'component': name, 'status': 'unavailable',
                                   'reason': f'{type(exc).__name__}: {exc}'})
                missing.append(name)
                continue
            if name == 'board_scores' and not count:
                components.append({'component': name, 'status': 'derived',
                                   'reason': 'no board score row; adapter derives member aggregate'})
                continue
            state = 'stored' if count else 'unavailable'
            components.append({'component': name, 'status': state, 'count': count})
            if required and not count:
                missing.append(name)
        return {
            'status': 'ready' if not missing else 'unavailable',
            'ready': not missing,
            'as_of_date': day,
            'membership_date': membership_date.isoformat(),
            'source': 'source PostgreSQL research snapshot',
            'components': components,
            'blocking_reasons': missing,
        }

    def universe(self, as_of: date, limit: int = 200,
                 extra_securities: Sequence[str] = ()) -> list[dict[str, Any]]:
        """Liquid stocks with both RAW and QFQ rows on as_of, plus explicit extras."""
        next_day = (as_of + timedelta(days=1)).isoformat()
        rows = self._fe(
            """select q.security_id, q.code, q.exchange, q.amount
               from market.klines_1d_qfq_2026 q
               join market.klines_1d_2026 r
                 on r.code = q.code and r.dt >= %s and r.dt < %s
               where q.dt = %s and q.amount > 0
               order by q.amount desc limit %s""",
            (as_of.isoformat(), next_day, as_of.isoformat(), int(limit)),
        )
        result = [dict(zip(('security_id', 'code', 'exchange', 'amount'), row)) for row in rows]
        seen = {item['security_id'] for item in result}
        extras = [item for item in extra_securities if item not in seen]
        if extras:
            extra_rows = self._fe(
                """select q.security_id, q.code, q.exchange, q.amount
                   from market.klines_1d_qfq_2026 q
                   join market.klines_1d_2026 r
                     on r.code = q.code and r.dt >= %s and r.dt < %s
                   where q.dt = %s and q.security_id = any(%s)""",
                (as_of.isoformat(), next_day, as_of.isoformat(), extras),
            )
            result.extend(dict(zip(('security_id', 'code', 'exchange', 'amount'), row))
                          for row in extra_rows)
        return result

    def bars(self, base_table: str, security_id: str, as_of: date, limit: int = 260) -> list[dict[str, Any]]:
        """Bars from the 2025/2026 partitions, ascending; dt is normalised to date."""
        cols = self.BAR_COLUMNS
        rows = self._fe(
            f"""select {cols} from (
                  select {cols} from {base_table}_2025
                   where security_id=%s and dt::date <= %s
                  union all
                  select {cols} from {base_table}_2026
                   where security_id=%s and dt::date <= %s
                ) q order by dt desc limit %s""",
            (security_id, as_of.isoformat(), security_id, as_of.isoformat(), int(limit)),
        )
        result = []
        for row in reversed(rows):
            item = dict(zip(('security_id', 'code', 'exchange', 'dt', 'open', 'high', 'low',
                             'close', 'vol', 'amount'), row))
            item['date'] = as_date(item['dt'])
            result.append(item)
        return result

    def liquidity_floor(self, as_of: date, quantile: float = 0.3,
                        min_yi: float = 1.5) -> float:
        """Full-market amount floor, independent of the bounded scoring sample."""
        next_day = (as_of + timedelta(days=1)).isoformat()
        rows = self._fe(
            """select q.amount from market.klines_1d_qfq_2026 q
               join market.klines_1d_2026 r
                 on r.code = q.code and r.dt >= %s and r.dt < %s
               where q.dt=%s and q.amount > 0""",
            (as_of.isoformat(), next_day, as_of.isoformat()),
        )
        amounts = sorted(float(row[0]) / 1e8 for row in rows)
        if not amounts:
            raise SourcePgError('no market amounts for liquidity floor')
        index = min(len(amounts) - 1, max(0, int(float(quantile) * (len(amounts) - 1))))
        return max(float(min_yi), amounts[index])

    def qfq_versions(self, security_id: str, as_of: date, limit: int = 260) -> list[str]:
        """Distinct QFQ adjustment versions in the bounded as-of window."""
        rows = self._fe(
            f"""select adjustment_version from (
                  select adjustment_version, dt from market.klines_1d_qfq_2025
                   where security_id=%s and dt::date <= %s
                  union all
                  select adjustment_version, dt from market.klines_1d_qfq_2026
                   where security_id=%s and dt::date <= %s
                  order by dt desc limit %s
                ) q group by adjustment_version""",
            (security_id, as_of.isoformat(), security_id, as_of.isoformat(), int(limit)),
        )
        return sorted({str(row[0]) for row in rows if row[0]})

    def benchmark(self, as_of: date) -> tuple[float, float]:
        rows = self._fe(
            """select bar_time, close from market.external_benchmark_klines
               where benchmark_id='tencent:sh_comp' and bar_time<=%s
               order by bar_time desc limit 21""",
            (as_of.isoformat(),),
        )
        if len(rows) < 20:
            raise SourcePgError('benchmark has fewer than 20 rows')
        closes = [float(r[1]) for r in rows]
        return closes[0], sum(closes[:20]) / 20.0

    def boards(self, codes: Sequence[str], as_of: date,
               membership_date: date | None = None,
               score_date: date | None = None) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        membership_day = (membership_date or as_of).isoformat()
        score_day = (score_date or as_of).isoformat()
        rows = self._fe(
            """select m.code, d.board_name, d.board_type, s.strength_score,
                      s.money_score, s.member_count, s.factor_version, s.metadata_json
               from strategy.board_membership_snapshot m
               join strategy.board_definitions d on d.board_id=m.board_id
               left join strategy.board_daily_scores s
                 on s.board_id=m.board_id and s.trade_date=%s
               where m.as_of_date=%s and m.code = any(%s)""",
            (score_day, membership_day, list(codes)),
        )
        result: dict[str, dict[str, Any]] = {}
        industries: dict[str, dict[str, Any]] = {}
        import json
        for row in rows:
            code, name, board_type, strength, money, members, version, metadata = row
            if not name:
                continue
            item = {
                'name': name, 'type': board_type, 'strength': strength,
                'money': money, 'members': members,
                'version': version or 'v1',
                'metadata': json.loads(metadata) if metadata else {},
            }
            current = result.get(code)
            if current is None or (item['strength'] or 0) > (current['strength'] or 0):
                result[code] = item
            if board_type == 'industry':
                candidate = {
                    'name': name,
                    'board_id': item['metadata'].get('board_id'),
                    'board_code': item['metadata'].get('board_code'),
                    'members': int(members) if isinstance(members, int) else 10 ** 9,
                }
                existing = industries.get(code)
                if existing is None or (candidate['members'], str(candidate['board_id'] or '')) < (
                        existing['members'], str(existing['board_id'] or '')):
                    industries[code] = candidate
        for code, item in result.items():
            item['industry'] = industries.get(code)
        return result

    def board_members(self, board_names: Sequence[str], as_of: date) -> dict[str, list[str]]:
        if not board_names:
            return {}
        rows = self._fe(
            """select d.board_name, m.code
               from strategy.board_membership_snapshot m
               join strategy.board_definitions d on d.board_id=m.board_id
               where m.as_of_date=%s and d.board_name = any(%s)""",
            (as_of.isoformat(), list(board_names)),
        )
        result: dict[str, list[str]] = {}
        for name, code in rows:
            result.setdefault(name, []).append(code)
        return result

    def reports(self, security_id: str, as_of: date) -> list[dict[str, Any]]:
        rows = self._fe(
            """select report_date, publish_date, eps, bps, roe, revenue, net_profit,
                      fiscal_period, standardized_values_json
               from market.external_stock_financial_metrics
               where security_id=%s and report_date<=%s
                 and coalesce(publish_date,'')<>'' and publish_date<=%s
               order by report_date desc limit 8""",
            (security_id, as_of.isoformat(), as_of.isoformat()),
        )
        result = []
        for row in rows:
            item = dict(zip(('report_date', 'publish_date', 'eps', 'bps', 'roe', 'revenue',
                             'net_profit', 'fiscal_period', 'std'), row))
            item['report_date'] = as_date(item['report_date'])
            item['publish_date'] = as_date(item['publish_date'])
            result.append(item)
        return result

    def board_flow(self, board_name: str, as_of: date, codes: Sequence[str]) -> dict[str, float]:
        """Aggregate member amount*return as a research flow estimate."""
        next_day = (as_of + timedelta(days=1)).isoformat()
        if not codes:
            return {'net_inflow_yi': 0.0, 'net_ratio_pct': 0.0,
                    'avg_pct': 0.0, 'amount_yi': 0.0, 'amount_change': 0.0,
                    'member_count': 0}
        rows = self._fe(
            """select q.code, q.amount, q.close,
                      (select r.close from market.klines_1d_2026 r
                        where r.code=q.code and r.dt < %s
                        order by r.dt desc limit 1) as prev_close,
                      (select r.amount from market.klines_1d_2026 r
                        where r.code=q.code and r.dt < %s
                        order by r.dt desc limit 1) as prev_amount
               from market.klines_1d_2026 q
               where q.dt >= %s and q.dt < %s and q.code = any(%s)""",
            (as_of.isoformat(), as_of.isoformat(), as_of.isoformat(), next_day, list(codes)),
        )
        net = 0.0
        amount_sum = 0.0
        prev_amount_sum = 0.0
        pct_sum = 0.0
        count = 0
        for code, amount, close, prev, prev_amount in rows:
            if not prev:
                continue
            amount = float(amount or 0.0)
            pct = (float(close) / float(prev) - 1.0) * 100.0
            net += amount * pct / 100.0
            amount_sum += amount
            prev_amount_sum += float(prev_amount or 0.0)
            pct_sum += pct
            count += 1
        return {
            'net_inflow_yi': net / 1e8,
            'net_ratio_pct': (net / amount_sum * 100.0) if amount_sum else 0.0,
            'avg_pct': (pct_sum / count) if count else 0.0,
            'amount_yi': amount_sum / 1e8,
            'amount_change': (amount_sum / prev_amount_sum - 1.0) if prev_amount_sum else 0.0,
            'member_count': count,
        }
