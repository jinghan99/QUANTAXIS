"""Compose source PostgreSQL snapshots into explicit funnel strategy inputs.

The reader lives in ``QAFetch.funnel.source_pg``. This module owns only the
strategy-side conversion: contract construction, PIT timestamps, model
inference and universe/calendar selection. It does not write databases, start
services or place orders.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from QUANTAXIS.QAFetch.funnel.source_pg import (
    SourcePgError, SourcePgReader, as_date, limit_ratio, ttm_eps,
)

from .contracts import (
    Evidence, FundamentalInput, InputCancelled, InputUnavailable, MarketInput,
    ProbabilityInput, RunContext, SectorInput, SpecialOverlay, StockInput,
)
from .sector_taxonomy import map_cycle_sector

SHANGHAI = ZoneInfo('Asia/Shanghai')


class SourcePgFunnelInputs:
    """Build a bounded, evidence-complete research scan from source PostgreSQL."""

    def __init__(
        self,
        reader: SourcePgReader,
        *,
        parameters: Any,
        model: Any,
        feature_builder: Callable[[pd.DataFrame], pd.DataFrame],
        as_of_date: date,
        decision_time: datetime,
        universe_limit: int = 200,
        name_map: dict[str, str] | None = None,
        extra_securities: Sequence[str] = (),
        volume_ratio_mode: str = 'kline',
        fundamental_mode: str = 'external',
        board_flow_mode: str = 'member_aggregate',
        board_flow_reader: Any = None,
        require_after_close: bool = True,
    ):
        if decision_time.tzinfo is None:
            raise ValueError('decision_time requires timezone')
        if decision_time < datetime.combine(as_of_date, time(15), SHANGHAI):
            raise ValueError('decision_time must be after the as-of close')
        self.reader = reader
        self.parameters = parameters
        self.model = model
        self.feature_builder = feature_builder
        self.as_of_date = as_of_date
        self.decision_time = decision_time
        self._cycle_diagnostics: dict[str, Any] = {}
        self.universe_limit = int(universe_limit)
        self.name_map = dict(name_map or {})
        self.extra_securities = tuple(extra_securities)
        if volume_ratio_mode not in ('kline', 'neutral'):
            raise ValueError('volume_ratio_mode must be kline or neutral')
        self.volume_ratio_mode = volume_ratio_mode
        if fundamental_mode not in ('external', 'source_missing'):
            raise ValueError('fundamental_mode must be external or source_missing')
        self.fundamental_mode = fundamental_mode
        if board_flow_mode not in ('member_aggregate', 'snapshot'):
            raise ValueError('board_flow_mode must be member_aggregate or snapshot')
        if board_flow_mode == 'snapshot' and board_flow_reader is None:
            raise ValueError('snapshot board_flow_mode requires an explicit board flow reader')
        if board_flow_mode == 'member_aggregate' and board_flow_reader is not None:
            raise ValueError('board flow reader is only valid with snapshot board_flow_mode')
        self.board_flow_mode = board_flow_mode
        self.board_flow_reader = board_flow_reader
        self.require_after_close = bool(require_after_close)
        self._last_report: dict[str, Any] = {}

    def preflight(self) -> dict[str, Any]:
        report = self.reader.preflight(self.as_of_date)
        model_report = self.model.source.describe()
        report = dict(report)
        report['components'] = list(report.get('components', [])) + [model_report]
        if model_report.get('status') != 'available':
            report['ready'] = False
            report['status'] = 'unavailable'
            report['blocking_reasons'] = list(report.get('blocking_reasons', [])) + [
                'model: ' + str(model_report.get('reason', 'unavailable'))]
        report.update({
            'parameter_version': self.parameters.version,
            'parameter_hash': self.parameters.hash,
            'universe_limit': self.universe_limit,
            'mode': 'research',
        })
        return report

    def load(self, run_id: str, budget: Decimal, universe_version: str | None = None, *,
             cancelled: Callable[[], bool] | None = None,
             progress: Callable[[int, int], None] | None = None):
        if not isinstance(budget, Decimal) or not budget.is_finite() or budget <= 0:
            raise InputUnavailable('positive Decimal research budget required')
        self._ensure_not_cancelled(cancelled)
        preflight = self.preflight()
        if not preflight.get('ready'):
            raise InputUnavailable('source preflight unavailable: ' +
                                   '; '.join(preflight.get('blocking_reasons', [])))
        self._ensure_not_cancelled(cancelled)
        universe = self.reader.universe(self.as_of_date, self.universe_limit,
                                         extra_securities=self.extra_securities)
        if len(universe) < 50:
            raise InputUnavailable('fewer than 50 liquid securities with RAW/QFQ rows')
        membership_date = self.reader.latest_membership_date(self.as_of_date)
        boards = self.reader.boards([item['code'] for item in universe], self.as_of_date,
                                     membership_date=membership_date, score_date=self.as_of_date)
        candidates = []
        for index, item in enumerate(universe, 1):
            self._ensure_not_cancelled(cancelled)
            # 加载阶段每只证券都要刷心跳：一次 bars 读取在冷缓存下可达数秒，
            # 100 只一批会让心跳间隔突破看门狗阈值（180s）而被误判为已死。
            if progress is not None and (index % 10 == 0 or index == len(universe)):
                progress(index, len(universe))
            qfq = self.reader.bars('market.klines_1d_qfq', item['security_id'], self.as_of_date)
            raw = self.reader.bars('market.klines_1d', item['security_id'], self.as_of_date, limit=10)
            if len(qfq) < 200 or len(raw) < 2:
                continue
            if qfq[-1]['date'] != self.as_of_date or raw[-1]['date'] != self.as_of_date:
                continue
            item = dict(item, qfq=qfq, raw=raw, dates=tuple(r['date'] for r in qfq[-200:]))
            candidates.append(item)
        if not candidates:
            raise InputUnavailable('no security has 200 bars ending at the as-of date')
        counter = Counter(c['dates'] for c in candidates)
        calendar = counter.most_common(1)[0][0]
        selected = [c for c in candidates if c['dates'] == calendar]
        if len(selected) < 50:
            raise InputUnavailable('fewer than 50 securities share the 200-date calendar')

        self._ensure_not_cancelled(cancelled)
        index_close, index_ma20 = self.reader.benchmark(self.as_of_date)
        board_names = sorted({boards[c['code']]['name'] for c in selected if c['code'] in boards})
        if self.board_flow_mode == 'snapshot':
            snapshot_flows = self.board_flow_reader.latest(self.as_of_date, board_names)
            members: dict[str, list[str]] = {}
            board_flows: dict[str, dict[str, float]] = {}
            flow_times = sorted({item['observed_at'] for item in snapshot_flows.values()})
            flow_observed_at = flow_times[-1] if flow_times else None
            if flow_observed_at is None:
                flow_phase = None
            else:
                flow_phase = ('after_close'
                              if datetime.fromisoformat(flow_observed_at)
                              .astimezone(SHANGHAI).time() >= time(15, 0) else 'intraday')
            if (snapshot_flows and self.require_after_close
                    and flow_phase != 'after_close'):
                raise InputUnavailable(
                    f'board flow snapshot observed intraday at {flow_observed_at}; '
                    're-collect after the as-of close')
        else:
            snapshot_flows = {}
            flow_observed_at = None
            flow_phase = None
            members = self.reader.board_members(board_names, membership_date)
            board_flows = {
                name: (self.reader.board_flow(name, self.as_of_date, members.get(name, []))
                       if name in members else {'net_inflow_yi': 0.0, 'net_ratio_pct': 0.0,
                                                'avg_pct': 0.0, 'amount_yi': 0.0, 'amount_change': 0.0,
                                                'member_count': 0})
                for name in board_names
            }
        allowed = self._allowed_sectors(selected, boards, board_flows, snapshot_flows)
        covered = sum(1 for c in selected if boards.get(c['code'], {}).get('name') in allowed)
        coverage = covered / len(selected)
        minimum = float(self.parameters.resolved['sector_gate_min_coverage'])
        if coverage < minimum:
            # Source fallback: extend the gate with the most common universe boards
            # until the declared universe coverage reaches the configured floor.
            counts = Counter(boards[c['code']]['name'] for c in selected
                             if c['code'] in boards)
            for name, _ in counts.most_common():
                if name in allowed:
                    continue
                allowed.append(name)
                covered = sum(1 for c in selected
                              if boards.get(c['code'], {}).get('name') in allowed)
                coverage = covered / len(selected)
                if coverage >= minimum:
                    break
        phase = self._cycle_phase(selected, boards)
        market = MarketInput(
            phase=phase, fear_greed_index=50.0, index_close=index_close,
            index_ma20=index_ma20, allowed_sectors=tuple(allowed),
            sector_gate_active=bool(allowed), sector_coverage=coverage,
            sector_sample_count=len(selected),
            evidence=self._evidence('source_macro_cross_section', 'funnel-macro-v1'),
        )

        stocks = []
        skipped = []
        for item in selected:
            self._ensure_not_cancelled(cancelled)
            board = boards.get(item['code'])
            if not board or not board.get('name'):
                skipped.append((item['security_id'], 'no board membership'))
                continue
            try:
                stock = self._build_stock(item, board, board_flows, membership_date,
                                          snapshot_flows.get(board['name']))
            except (InputUnavailable, SourcePgError, ValueError) as exc:
                skipped.append((item['security_id'], f'{type(exc).__name__}: {exc}'))
                continue
            stocks.append(stock)
        if len(stocks) < 50:
            detail = '; '.join(f'{security_id}: {reason}'
                               for security_id, reason in skipped[:3])
            raise InputUnavailable(
                f'only {len(stocks)} securities have complete inputs; 50 required'
                + (f'; first_skips={detail}' if detail else ''))
        amount_floor = self.reader.liquidity_floor(
            self.as_of_date, float(self.parameters.resolved['liq_amount_quantile']),
            float(self.parameters.resolved['liq_min_amount_yi']))
        version = universe_version or (
            f'{getattr(self.reader, "source_name", "source_pg")}:'
            f'{self.as_of_date.isoformat()}:top_amount:{self.universe_limit}')
        context = RunContext(
            run_id=run_id, as_of_date=self.as_of_date, decision_time=self.decision_time,
            trading_dates=tuple(calendar), universe_version=version, budget_yuan=budget,
        )
        self._last_report = {
            'preflight': preflight, 'selected': len(selected), 'loaded': len(stocks),
            'skipped': skipped[:50], 'calendar_first': str(calendar[0]),
            'calendar_last': str(calendar[-1]), 'phase': phase,
            'cycle': self._cycle_diagnostics,
            'allowed_sectors': allowed, 'coverage': coverage,
            'board_count': len(board_names), 'membership_date': str(membership_date),
            'amount_floor_yi': amount_floor, 'volume_ratio_mode': self.volume_ratio_mode,
            'fundamental_mode': self.fundamental_mode,
            'board_flow_mode': self.board_flow_mode,
            'board_flow_source': (getattr(self.board_flow_reader, 'source', None)
                                  if self.board_flow_mode == 'snapshot' else None),
            'board_flow_available_boards': (len(snapshot_flows)
                                            if self.board_flow_mode == 'snapshot' else None),
            'board_flow_observed_at': flow_observed_at,
            'board_flow_phase': flow_phase,
            'board_flow_require_after_close': self.require_after_close,
            'board_flow_missing_boards': (
                sorted(set(board_names) - set(snapshot_flows))[:20]
                if self.board_flow_mode == 'snapshot' else None),
        }
        return context, market, stocks

    @staticmethod
    def _ensure_not_cancelled(cancelled: Callable[[], bool] | None) -> None:
        if cancelled is not None and cancelled():
            raise InputCancelled('cancelled before the live input load completed')

    @property
    def last_report(self) -> dict[str, Any]:
        return dict(self._last_report)

    def _evidence(self, source: str, version: str, observed: date | None = None,
                  available: datetime | None = None) -> Evidence:
        observed = observed or self.as_of_date
        available = available or datetime.combine(self.as_of_date, time(16, 0), SHANGHAI)
        return Evidence(source, version, observed, available)

    def _board_score(self, board: dict[str, Any], flow: dict[str, Any],
                     snapshot_flow: dict[str, Any] | None = None) -> float:
        if snapshot_flow is not None:
            return max(0.0, min(100.0, float(snapshot_flow['board_flow_score'])))
        value = board.get('money')
        if board.get('is_flow_proxy') and value is not None:
            # A proxy money score is not real board fund flow. Keep it out of
            # the sector score; it may still be visible in metadata/evidence.
            value = None
        if value is None:
            value = board.get('strength')
        if value is None:
            # Matches the source board money score: 50 + amount_change * 35.
            value = 50.0 + float(flow.get('amount_change') or 0.0) * 35.0
        return max(0.0, min(100.0, float(value)))

    def _allowed_sectors(self, selected: Sequence[dict[str, Any]],
                         boards: dict[str, dict[str, Any]],
                         board_flows: dict[str, dict[str, Any]],
                         snapshot_flows: dict[str, dict[str, Any]] | None = None
                         ) -> list[str]:
        snapshot_flows = snapshot_flows or {}
        ranked = sorted(
            {(b['name'], self._board_score(b, board_flows.get(b['name'], {}),
                                           snapshot_flows.get(b['name'])))
             for b in boards.values() if b.get('name')},
            key=lambda item: (-item[1], item[0]),
        )
        if not ranked:
            raise InputUnavailable('no board scores available')
        allowed = [name for name, _ in ranked[:12]]
        if not allowed:
            raise InputUnavailable('no allowed sectors')
        return allowed

    def _cycle_phase(self, selected: Sequence[dict[str, Any]],
                     boards: dict[str, dict[str, Any]]) -> str:
        """Choose the cycle phase from mapped industry boards, not concept flows."""
        by_cycle: dict[str, list[float]] = {}
        for item in selected:
            board = boards.get(item['code'])
            if not board:
                continue
            industry = (board.get('industry') or {}).get('name')
            cycle = map_cycle_sector(industry)
            if cycle is None:
                continue
            pct = (float(item['raw'][-1]['close']) / float(item['raw'][-2]['close']) - 1.0) * 100.0
            by_cycle.setdefault(cycle, []).append(pct)
        if not by_cycle:
            raise InputUnavailable('cycle phase: no industry board mapped to a cycle sector')
        scores: dict[str, float | None] = {}
        observations: dict[str, int] = {}
        for phase, info in self.parameters.rules['cycle_sectors'].items():
            values = [v for sector in info['sectors'] for v in by_cycle.get(sector, [])]
            scores[phase] = sum(values) / len(values) if values else None
            observations[phase] = len(values)
        observed = {phase: value for phase, value in scores.items() if value is not None}
        if not observed:
            raise InputUnavailable('cycle phase: mapped industries have no phase observations')
        self._cycle_diagnostics = {'scores': scores, 'observations': observations,
                                   'mapped_cycles': {key: len(value) for key, value in by_cycle.items()}}
        return max(observed, key=lambda phase: (observed[phase], -list(scores).index(phase)))

    def _build_stock(self, item: dict[str, Any], board: dict[str, Any],
                     board_flows: dict[str, dict[str, float]],
                     membership_date: date,
                     snapshot_flow: dict[str, Any] | None = None) -> StockInput:
        raw = item['raw']
        qfq = item['qfq']
        close = float(raw[-1]['close'])
        prev_close = float(raw[-2]['close'])
        if close <= 0 or prev_close <= 0:
            raise InputUnavailable('nonpositive raw close')
        amount_yuan = float(raw[-1]['amount'])
        pct = (close / prev_close - 1.0) * 100.0
        previous_vols = [float(r['vol']) for r in raw[-6:-1] if float(r['vol']) > 0]
        vol_ratio = (float(raw[-1]['vol']) / (sum(previous_vols) / len(previous_vols))
                     if previous_vols else 0.0)
        if self.volume_ratio_mode == 'neutral':
            vol_ratio = 1.0
        reports = self.reader.reports(item['security_id'], self.as_of_date)
        if self.fundamental_mode == 'source_missing':
            # The source 11-02 scan ran with missing financial metrics; its
            # fundamental score reduced to the amount bonus. Keep that explicit
            # parity mode instead of importing newer external financial data.
            available = datetime.combine(self.as_of_date, time(16, 0), SHANGHAI)
            fund = FundamentalInput(
                pe=0.0, pb=0.0, pe_quality='reported', pb_quality='verified',
                revenue_growth_pct=0.0, profit_growth_pct=0.0, roe_pct=0.0,
                debt_ratio_pct=0.0, northbound_ratio_pct=0.0,
                dividend_yield_pct=0.0, turnover_ratio_pct=0.0,
                float_market_value_yi=0.0, report_period=self.as_of_date,
                evidence=self._evidence('source_financial_metrics_missing',
                                        'source_missing_v1', self.as_of_date, available),
            )
        else:
            eps, latest = ttm_eps(reports)
            if not latest or not reports or not latest.get('report_date'):
                raise InputUnavailable('no published financial report')
            bps = float(latest.get('bps') or 0.0)
            pe = close / eps if eps and eps > 0 else 0.0
            pb = close / bps if bps > 0 else 0.0
            std_value = latest.get('std') or {}
            std = json.loads(std_value) if isinstance(std_value, str) else dict(std_value)
            publish = latest.get('publish_date')
            available = (datetime.combine(publish, time(15, 0), SHANGHAI)
                         if publish else datetime.combine(self.as_of_date, time(16, 0), SHANGHAI))
            fund = FundamentalInput(
                pe=pe, pb=pb, pe_quality='reported', pb_quality='verified',
                revenue_growth_pct=float(std.get('total_operating_rev_yoy') or 0.0),
                profit_growth_pct=float(std.get('net_profit_attr_parent_yoy') or 0.0),
                roe_pct=float(latest.get('roe') or 0.0),
                debt_ratio_pct=float(std.get('debt_asset_ratio') or 0.0),
                northbound_ratio_pct=0.0, dividend_yield_pct=0.0,
                turnover_ratio_pct=0.0, float_market_value_yi=0.0,
                report_period=latest['report_date'],
                evidence=self._evidence(
                    'source_external_financial_metrics',
                    f'reported:{latest.get("fiscal_period") or latest["report_date"]}',
                    latest['report_date'], available),
            )
        if snapshot_flow is not None:
            board_score = float(snapshot_flow['board_flow_score'])
            board_net_yi = float(snapshot_flow['real_main_flow_yi'])
            board_ratio = float(snapshot_flow['real_main_flow_ratio'])
            flow_evidence = Evidence(
                f"board_flow_snapshot:{snapshot_flow['source']}",
                f"{snapshot_flow['factor_version']}@{snapshot_flow['observed_at']}"
                f":{snapshot_flow['source_quality']}",
                date.fromisoformat(snapshot_flow['as_of_date']),
                snapshot_flow['available_at'])
        elif self.board_flow_mode == 'snapshot':
            raise InputUnavailable(
                f"board flow snapshot unavailable for board {board['name']!r}")
        else:
            flow = board_flows.get(board['name'], {'net_inflow_yi': 0.0, 'net_ratio_pct': 0.0,
                                                     'avg_pct': 0.0, 'amount_yi': 0.0, 'amount_change': 0.0,
                                                     'member_count': 0})
            board_score = self._board_score(board, flow)
            board_net_yi = float(flow['net_inflow_yi'])
            board_ratio = float(flow['net_ratio_pct'])
            flow_evidence = self._evidence(
                'source_board_member_aggregate', 'member_amount_pct_v1')
        membership_available = datetime.combine(
            membership_date, time(18, 0), SHANGHAI)
        membership_observed = (board.get('metadata') or {}).get(
            'membership_observed_at')
        if membership_observed:
            membership_available = datetime.fromisoformat(str(membership_observed))
            if membership_available.tzinfo is None:
                raise InputUnavailable(
                    'board membership observed_at requires timezone')
        sector = SectorInput(
            stock_flow_score=max(0.0, min(100.0, 50.0 + pct * 4.0 + (vol_ratio - 1.0) * 10.0)),
            net_inflow_yi=amount_yuan * pct / 100.0 / 1e8,
            volume_ratio=vol_ratio,
            board_flow_score=board_score,
            board_net_inflow_yi=board_net_yi,
            board_net_ratio_pct=board_ratio,
            evidence=flow_evidence,
            membership_evidence=self._evidence(
                'source_board_membership_snapshot', membership_date.isoformat(),
                membership_date, membership_available),
        )
        frame = pd.DataFrame([
            dict(date=r['date'], security_id=item['security_id'],
                 open=float(r['open']), high=float(r['high']), low=float(r['low']),
                 close=float(r['close']), volume=float(r['vol']) * 100.0,
                 amount=float(r['amount']))
            for r in qfq[-200:]
        ])
        versions = self.reader.qfq_versions(item['security_id'], self.as_of_date)
        if not versions:
            raise InputUnavailable('missing QFQ adjustment version')
        # 2025 rows may carry v1 while 2026 rows carry v1_rebuild; preserve the
        # observed version set in evidence and let the adjacent-close quarantine
        # decide whether the window is usable.
        raw_ev = self._evidence('source_klines_1d', str(self.as_of_date))
        qfq_ev = self._evidence('source_klines_1d_qfq', '+'.join(versions))
        probability = self._probability(item['security_id'], frame, raw_ev)
        name = self.name_map.get(item['code'], item['code'])
        ratio = limit_ratio(item['code'], name)
        industry = (board.get('industry') or {}).get('name')
        cycle_sector = map_cycle_sector(industry)
        return StockInput(
            security_id=item['security_id'], name=name, sector=board['name'],
            raw_close=close, raw_previous_close=prev_close, amount_yuan=amount_yuan,
            minimum_lot=100, volume_unit='shares', amount_unit='yuan',
            raw_high_limit=round(prev_close * (1.0 + ratio), 2),
            raw_low_limit=round(prev_close * (1.0 - ratio), 2),
            is_st='ST' in name.upper(), suspended=False,
            listed_date=qfq[0]['date'],
            raw_evidence=raw_ev, qfq_bars=frame, qfq_evidence=qfq_ev,
            adjustment_anchor=self.as_of_date, adjustment_method='source_qfq_v1',
            sector_input=sector, fundamental=fund, probability=probability,
            overlay=SpecialOverlay(False, self._evidence(
                'special_overlay_registry', 'v1', self.as_of_date,
                datetime.combine(self.as_of_date, time(16, 10), SHANGHAI))),
            crowding_tags=(f'sector:{board["name"]}',),
            industry=industry, cycle_sector=cycle_sector,
        )

    def _probability(self, security_id: str, frame: pd.DataFrame,
                     evidence: Evidence) -> ProbabilityInput:
        prediction = self.model.infer(
            frame, security_id=security_id, as_of_date=self.as_of_date,
            decision_time=self.decision_time, evidence=evidence,
            parameter_hash=self.parameters.hash,
            adjustment_anchor=self.as_of_date,
            adjustment_method='source_qfq_v1',
            volume_unit='shares', amount_unit='yuan',
        )
        return prediction.probability_input
