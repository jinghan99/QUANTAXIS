"""PIT-safe forward outcome tracking for funnel research signals.

A signal is only evaluated when it existed before the entry day's open.  Entry
is the next trading day's open after signal creation (T+1 rule); exit is the
close of the Nth trading day after entry, so a 1-day outcome already respects
A-share T+1.  This module is pure calculation plus an injectable source/repository.
"""
from __future__ import annotations

import math
import statistics
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable, Sequence
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')
DEFAULT_HORIZONS = (1, 3, 5, 10, 20)
DEFAULT_SIGNALS = ('buy', 'watch')
TERMINAL_STATUSES = ('matured', 'entry_unavailable', 'suspended', 'limit_up_entry',
                     'no_exit_bar')


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(SHANGHAI)


def entry_trading_day(created_at: Any, trading_days: Sequence[str],
                      as_of_date: str | None = None) -> str | None:
    """First trading day whose open is strictly after the signal was known.

    A signal created before 09:30 CST on a trading day may enter that day's open;
    anything later enters the next trading day.  Missing creation time falls back
    to the day after ``as_of_date`` (scans are after-close research runs).
    """
    moment = _as_datetime(created_at)
    if moment is not None:
        day = moment.date().isoformat()
        before_open = (moment.hour, moment.minute) < (9, 30)
        for item in trading_days:
            if item > day or (before_open and item == day):
                return item
        return None
    if as_of_date:
        for item in trading_days:
            if item > as_of_date:
                return item
    return None


def exit_trading_day(entry_day: str, horizon: int, trading_days: Sequence[str]) -> str | None:
    if horizon < 1:
        raise ValueError('horizon must be >= 1 trading day')
    try:
        index = trading_days.index(entry_day)
    except ValueError:
        return None
    target = index + int(horizon)
    return trading_days[target] if target < len(trading_days) else None


def limit_ratio(security_id: str, name: str | None = None) -> float:
    """A-share daily price limit for entry feasibility checks."""
    upper_name = (name or '').upper()
    if 'ST' in upper_name:
        return 0.05 if not security_id.startswith(('SZ:300', 'SH:688', 'BJ:')) else 0.20
    if security_id.startswith('BJ:'):
        return 0.30
    if security_id.startswith(('SZ:300', 'SH:688')):
        return 0.20
    return 0.10


def is_limit_up_entry(raw_open: float, previous_raw_close: float,
                      security_id: str, name: str | None = None) -> bool:
    if not raw_open or not previous_raw_close or previous_raw_close <= 0:
        return False
    return raw_open / previous_raw_close - 1.0 >= limit_ratio(security_id, name) - 0.002


def net_return(entry_price: float, exit_price: float, cost_bps: float) -> float:
    return exit_price / entry_price - 1.0 - float(cost_bps) / 10000.0


def wilson_interval(wins: int, total: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if total <= 0:
        return None, None
    p = wins / total
    denominator = 1.0 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def summarize(trades: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate matured trades by signal and horizon; pending rows are counted separately."""
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    pending: dict[str, int] = {}
    modes: dict[str, int] = {}
    total = 0
    for row in trades:
        total += 1
        mode = str(row.get('data_mode') or 'unverified')
        modes[mode] = modes.get(mode, 0) + 1
        if row.get('status') != 'matured':
            status = str(row.get('status') or 'unknown')
            pending[status] = pending.get(status, 0) + 1
            continue
        key = (str(row.get('signal') or 'unknown'), int(row.get('horizon') or 0))
        groups.setdefault(key, []).append(row)
    items = []
    for (signal, horizon), rows in sorted(groups.items()):
        values = [float(row['return_net']) for row in rows
                  if row.get('return_net') is not None]
        if not values:
            continue
        wins = sum(1 for value in values if value > 0)
        excess = [float(row['excess_return']) for row in rows
                  if row.get('excess_return') is not None]
        excess_wins = sum(1 for value in excess if value > 0)
        gains = sum(value for value in values if value > 0)
        losses = -sum(value for value in values if value < 0)
        low, high = wilson_interval(wins, len(values))
        items.append({
            'signal': signal, 'horizon': horizon, 'n': len(values),
            'wins': wins, 'win_rate': round(wins / len(values), 6),
            'win_rate_ci95': [None if low is None else round(low, 6),
                              None if high is None else round(high, 6)],
            'average_net_return': round(statistics.mean(values), 6),
            'median_net_return': round(statistics.median(values), 6),
            'stdev_net_return': round(statistics.pstdev(values), 6) if len(values) > 1 else 0.0,
            'min_net_return': round(min(values), 6),
            'max_net_return': round(max(values), 6),
            'profit_factor': round(gains / losses, 4) if losses > 0 else None,
            'benchmark_n': len(excess),
            'excess_win_rate': round(excess_wins / len(excess), 6) if excess else None,
            'average_excess_return': round(statistics.mean(excess), 6) if excess else None,
        })
    return {'total_rows': total, 'matured_rows': sum(item['n'] for item in items),
            'pending': pending, 'data_modes': modes, 'groups': items}


class PitGateFailed(RuntimeError):
    """Strict-PIT audit rejected a run before any outcome was computed."""

    def __init__(self, audit: dict[str, Any]):
        self.audit = audit
        super().__init__('strict PIT rejected run: ' +
                         '; '.join(audit.get('blocking_reasons') or ['unknown reason']))


class ForwardOutcomeRunner:
    """Evaluate funnel candidates; the source is read-only and injected."""

    def __init__(self, source: Any, *, horizons: Sequence[int] = DEFAULT_HORIZONS,
                 cost_bps: float = 15.0, signals: Sequence[str] = DEFAULT_SIGNALS,
                 pit_audit: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
                 require_pit: bool = False):
        self.source = source
        self.horizons = tuple(sorted({int(item) for item in horizons if int(item) >= 1}))
        if not self.horizons:
            raise ValueError('at least one positive horizon is required')
        self.cost_bps = float(cost_bps)
        self.signals = tuple(signals)
        self.pit_audit = pit_audit
        self.require_pit = bool(require_pit)
        if self.require_pit and self.pit_audit is None:
            raise ValueError('strict PIT requires a pit_audit callable')

    def evaluate_run(self, run: dict[str, Any],
                     candidates: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        audit = None
        if self.require_pit and self.pit_audit is not None:
            audit = self.pit_audit(run)
            if not audit.get('ready'):
                raise PitGateFailed(audit)
        as_of = str((run.get('parameters') or {}).get('as_of_date') or run.get('as_of_date') or '')
        created = run.get('created_at')
        latest = self.source.latest_market_date()
        start = as_of or (created or '')[:10]
        if not start:
            return []
        calendar = self.source.calendar(
            (date.fromisoformat(start) - timedelta(days=10)).isoformat(),
            (date.fromisoformat(start) + timedelta(days=120)).isoformat())
        entry_day = entry_trading_day(created, calendar, as_of_date=as_of or None)
        if not entry_day:
            return []
        rows: list[dict[str, Any]] = []
        horizon_exits = {h: exit_trading_day(entry_day, h, calendar) for h in self.horizons}
        last_needed = max((item for item in horizon_exits.values() if item), default=entry_day)
        data_start = min(as_of or entry_day, entry_day)
        benchmark = self.source.benchmark(data_start, last_needed)
        for candidate in candidates:
            signal = str(candidate.get('signal') or '')
            if signal not in self.signals:
                continue
            security_id = str(candidate.get('security_id') or '')
            if security_id.count(':') != 1:
                continue
            name = candidate.get('name')
            details = candidate.get('details') or {}
            bars = self.source.bars(security_id, data_start, last_needed)
            entry_bar = bars.get(entry_day)
            previous = [(day, item) for day, item in bars.items() if day < entry_day]
            previous_raw = previous[-1][1].get('raw_close') if previous else None
            for horizon in self.horizons:
                exit_day = horizon_exits[horizon]
                row = {
                    'run_id': run.get('run_id'), 'security_id': security_id, 'name': name,
                    'signal': signal, 'as_of_date': as_of, 'signal_created_at': created,
                    'entry_date': entry_day, 'exit_date': exit_day, 'horizon': horizon,
                    'cost_bps': self.cost_bps, 'status': 'pending',
                    'model_version': (run.get('result') or {}).get('model_version'),
                    'parameter_version': run.get('parameter_version'),
                    'sector': candidate.get('sector'),
                    'industry': details.get('industry'), 'cycle_sector': details.get('cycle_sector'),
                    'market_phase': details.get('market_phase'),
                    'data_mode': 'pit' if self.require_pit else 'forward',
                    'pit_ready': bool(audit and audit.get('ready')),
                }
                if entry_day > latest:
                    row['status'] = 'pending'
                    rows.append(row)
                    continue
                if entry_bar is None or not entry_bar.get('raw_open') or not entry_bar.get('qfq_open'):
                    row['status'] = 'suspended'
                    rows.append(row)
                    continue
                if is_limit_up_entry(float(entry_bar['raw_open']), float(previous_raw or 0),
                                     security_id, str(name or '')):
                    row['status'] = 'limit_up_entry'
                    rows.append(row)
                    continue
                if not exit_day or exit_day > latest:
                    row['status'] = 'pending'
                    rows.append(row)
                    continue
                exit_bar = bars.get(exit_day)
                if exit_bar is None or not exit_bar.get('qfq_close'):
                    row['status'] = 'no_exit_bar'
                    rows.append(row)
                    continue
                gross = float(exit_bar['qfq_close']) / float(entry_bar['qfq_open']) - 1.0
                net = gross - self.cost_bps / 10000.0
                benchmark_return = None
                if benchmark.get(entry_day) and benchmark.get(exit_day):
                    benchmark_return = float(benchmark[exit_day]) / float(benchmark[entry_day]) - 1.0
                row.update({
                    'status': 'matured', 'entry_price': float(entry_bar['qfq_open']),
                    'exit_price': float(exit_bar['qfq_close']),
                    'return_gross': round(gross, 8), 'return_net': round(net, 8),
                    'benchmark_return': None if benchmark_return is None else round(benchmark_return, 8),
                    'excess_return': (None if benchmark_return is None
                                      else round(net - benchmark_return, 8)),
                })
                rows.append(row)
        return rows

    def evaluate(self, runs: Iterable[tuple[dict[str, Any], Sequence[dict[str, Any]]]],
                 repository: Any | None = None, now: Any = None) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for run, candidates in runs:
            rows.extend(self.evaluate_run(run, candidates))
        if repository is not None:
            repository.upsert_trades(rows)
        return dict(summarize(rows), evaluated_at=(now or datetime.now(timezone.utc)).isoformat())
