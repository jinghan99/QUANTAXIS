"""Serialize explicit funnel contracts for a frozen MongoDB input snapshot.

No strategy calculation, database access or model inference happens here. The
snapshot stores already-validated contracts so a later run can reproduce the
same bounded inputs without re-reading the source database.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pandas as pd

from .contracts import (
    Evidence, FundamentalInput, MarketInput, ProbabilityInput, RunContext,
    SectorInput, SpecialOverlay, StockInput,
)


def encode_evidence(value: Evidence) -> dict[str, Any]:
    return {
        'source': value.source,
        'version': value.version,
        'observed_date': value.observed_date.isoformat(),
        'available_at': value.available_at.isoformat(),
    }


def decode_evidence(value: dict[str, Any]) -> Evidence:
    return Evidence(
        source=str(value['source']),
        version=str(value['version']),
        observed_date=date.fromisoformat(str(value['observed_date'])),
        available_at=datetime.fromisoformat(str(value['available_at'])),
    )


def encode_context(context: RunContext) -> dict[str, Any]:
    return {
        'run_id': context.run_id,
        'as_of_date': context.as_of_date.isoformat(),
        'decision_time': context.decision_time.isoformat(),
        'trading_dates': [day.isoformat() for day in context.trading_dates],
        'universe_version': context.universe_version,
        'budget_yuan': str(context.budget_yuan),
        'environment': context.environment,
        'strategy_id': context.strategy_id,
    }


def decode_context(value: dict[str, Any]) -> RunContext:
    return RunContext(
        run_id=str(value['run_id']),
        as_of_date=date.fromisoformat(str(value['as_of_date'])),
        decision_time=datetime.fromisoformat(str(value['decision_time'])),
        trading_dates=tuple(date.fromisoformat(day) for day in value['trading_dates']),
        universe_version=str(value['universe_version']),
        budget_yuan=Decimal(str(value['budget_yuan'])),
        environment=str(value.get('environment', 'dev')),
        strategy_id=str(value.get('strategy_id', 'funnel')),
    )


def encode_market(value: MarketInput) -> dict[str, Any]:
    return {
        'phase': value.phase,
        'fear_greed_index': value.fear_greed_index,
        'index_close': value.index_close,
        'index_ma20': value.index_ma20,
        'allowed_sectors': list(value.allowed_sectors),
        'sector_gate_active': value.sector_gate_active,
        'sector_coverage': value.sector_coverage,
        'sector_sample_count': value.sector_sample_count,
        'evidence': encode_evidence(value.evidence),
    }


def decode_market(value: dict[str, Any]) -> MarketInput:
    return MarketInput(
        phase=str(value['phase']),
        fear_greed_index=float(value['fear_greed_index']),
        index_close=float(value['index_close']),
        index_ma20=float(value['index_ma20']),
        allowed_sectors=tuple(str(item) for item in value['allowed_sectors']),
        sector_gate_active=bool(value['sector_gate_active']),
        sector_coverage=float(value['sector_coverage']),
        sector_sample_count=int(value['sector_sample_count']),
        evidence=decode_evidence(value['evidence']),
    )


def encode_sector(value: SectorInput) -> dict[str, Any]:
    return {
        'stock_flow_score': value.stock_flow_score,
        'net_inflow_yi': value.net_inflow_yi,
        'volume_ratio': value.volume_ratio,
        'board_flow_score': value.board_flow_score,
        'board_net_inflow_yi': value.board_net_inflow_yi,
        'board_net_ratio_pct': value.board_net_ratio_pct,
        'evidence': encode_evidence(value.evidence),
        'membership_evidence': encode_evidence(value.membership_evidence),
    }


def decode_sector(value: dict[str, Any]) -> SectorInput:
    return SectorInput(
        stock_flow_score=float(value['stock_flow_score']),
        net_inflow_yi=float(value['net_inflow_yi']),
        volume_ratio=float(value['volume_ratio']),
        board_flow_score=float(value['board_flow_score']),
        board_net_inflow_yi=float(value['board_net_inflow_yi']),
        board_net_ratio_pct=float(value['board_net_ratio_pct']),
        evidence=decode_evidence(value['evidence']),
        membership_evidence=decode_evidence(value['membership_evidence']),
    )


def encode_fundamental(value: FundamentalInput) -> dict[str, Any]:
    return {
        'pe': value.pe, 'pb': value.pb,
        'pe_quality': value.pe_quality, 'pb_quality': value.pb_quality,
        'revenue_growth_pct': value.revenue_growth_pct,
        'profit_growth_pct': value.profit_growth_pct,
        'roe_pct': value.roe_pct, 'debt_ratio_pct': value.debt_ratio_pct,
        'northbound_ratio_pct': value.northbound_ratio_pct,
        'dividend_yield_pct': value.dividend_yield_pct,
        'turnover_ratio_pct': value.turnover_ratio_pct,
        'float_market_value_yi': value.float_market_value_yi,
        'report_period': value.report_period.isoformat(),
        'evidence': encode_evidence(value.evidence),
    }


def decode_fundamental(value: dict[str, Any]) -> FundamentalInput:
    return FundamentalInput(
        pe=float(value['pe']), pb=float(value['pb']),
        pe_quality=str(value['pe_quality']), pb_quality=str(value['pb_quality']),
        revenue_growth_pct=float(value['revenue_growth_pct']),
        profit_growth_pct=float(value['profit_growth_pct']),
        roe_pct=float(value['roe_pct']), debt_ratio_pct=float(value['debt_ratio_pct']),
        northbound_ratio_pct=float(value['northbound_ratio_pct']),
        dividend_yield_pct=float(value['dividend_yield_pct']),
        turnover_ratio_pct=float(value['turnover_ratio_pct']),
        float_market_value_yi=float(value['float_market_value_yi']),
        report_period=date.fromisoformat(str(value['report_period'])),
        evidence=decode_evidence(value['evidence']),
    )


def encode_probability(value: ProbabilityInput) -> dict[str, Any]:
    return {
        'raw_probability': value.raw_probability,
        'calibrated_probability': value.calibrated_probability,
        'model_version': value.model_version,
        'calibration_version': value.calibration_version,
        'parameter_hash': value.parameter_hash,
        'training_end_date': value.training_end_date.isoformat(),
        'evidence': encode_evidence(value.evidence),
    }


def decode_probability(value: dict[str, Any]) -> ProbabilityInput:
    return ProbabilityInput(
        raw_probability=float(value['raw_probability']),
        calibrated_probability=float(value['calibrated_probability']),
        model_version=str(value['model_version']),
        calibration_version=str(value['calibration_version']),
        parameter_hash=str(value['parameter_hash']),
        training_end_date=date.fromisoformat(str(value['training_end_date'])),
        evidence=decode_evidence(value['evidence']),
    )


def encode_overlay(value: SpecialOverlay) -> dict[str, Any]:
    return {
        'applicable': value.applicable,
        'evidence': encode_evidence(value.evidence),
        'score': value.score, 'weight': value.weight,
        'buy_ready': value.buy_ready, 'sell': value.sell,
    }


def decode_overlay(value: dict[str, Any]) -> SpecialOverlay:
    return SpecialOverlay(
        applicable=bool(value['applicable']),
        evidence=decode_evidence(value['evidence']),
        score=None if value.get('score') is None else float(value['score']),
        weight=None if value.get('weight') is None else float(value['weight']),
        buy_ready=bool(value.get('buy_ready', False)),
        sell=bool(value.get('sell', False)),
    )


def encode_bars(frame: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    for row in frame.itertuples(index=False):
        rows.append({
            'date': row.date.isoformat() if hasattr(row.date, 'isoformat') else str(row.date),
            'security_id': str(row.security_id),
            'open': float(row.open), 'high': float(row.high),
            'low': float(row.low), 'close': float(row.close),
            'volume': float(row.volume), 'amount': float(row.amount),
        })
    return rows


def decode_bars(rows: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame([{
        'date': date.fromisoformat(str(row['date'])),
        'security_id': str(row['security_id']),
        'open': float(row['open']), 'high': float(row['high']),
        'low': float(row['low']), 'close': float(row['close']),
        'volume': float(row['volume']), 'amount': float(row['amount']),
    } for row in rows])


def encode_stock(value: StockInput) -> dict[str, Any]:
    return {
        'security_id': value.security_id,
        'name': value.name,
        'sector': value.sector,
        'raw_close': value.raw_close,
        'raw_previous_close': value.raw_previous_close,
        'amount_yuan': value.amount_yuan,
        'minimum_lot': value.minimum_lot,
        'volume_unit': value.volume_unit,
        'amount_unit': value.amount_unit,
        'raw_high_limit': value.raw_high_limit,
        'raw_low_limit': value.raw_low_limit,
        'is_st': value.is_st,
        'suspended': value.suspended,
        'listed_date': value.listed_date.isoformat(),
        'raw_evidence': encode_evidence(value.raw_evidence),
        'qfq_bars': encode_bars(value.qfq_bars),
        'qfq_evidence': encode_evidence(value.qfq_evidence),
        'adjustment_anchor': value.adjustment_anchor.isoformat(),
        'adjustment_method': value.adjustment_method,
        'sector_input': None if value.sector_input is None else encode_sector(value.sector_input),
        'fundamental': None if value.fundamental is None else encode_fundamental(value.fundamental),
        'probability': None if value.probability is None else encode_probability(value.probability),
        'overlay': None if value.overlay is None else encode_overlay(value.overlay),
        'crowding_tags': list(value.crowding_tags),
        'industry': value.industry,
        'cycle_sector': value.cycle_sector,
    }


def decode_stock(value: dict[str, Any]) -> StockInput:
    return StockInput(
        security_id=str(value['security_id']),
        name=str(value['name']),
        sector=str(value['sector']),
        raw_close=float(value['raw_close']),
        raw_previous_close=float(value['raw_previous_close']),
        amount_yuan=float(value['amount_yuan']),
        minimum_lot=int(value['minimum_lot']),
        volume_unit=str(value['volume_unit']),
        amount_unit=str(value['amount_unit']),
        raw_high_limit=float(value['raw_high_limit']),
        raw_low_limit=float(value['raw_low_limit']),
        is_st=bool(value['is_st']),
        suspended=bool(value['suspended']),
        listed_date=date.fromisoformat(str(value['listed_date'])),
        raw_evidence=decode_evidence(value['raw_evidence']),
        qfq_bars=decode_bars(value['qfq_bars']),
        qfq_evidence=decode_evidence(value['qfq_evidence']),
        adjustment_anchor=date.fromisoformat(str(value['adjustment_anchor'])),
        adjustment_method=str(value['adjustment_method']),
        sector_input=None if value.get('sector_input') is None else decode_sector(value['sector_input']),
        fundamental=None if value.get('fundamental') is None else decode_fundamental(value['fundamental']),
        probability=None if value.get('probability') is None else decode_probability(value['probability']),
        overlay=None if value.get('overlay') is None else decode_overlay(value['overlay']),
        crowding_tags=tuple(str(item) for item in value.get('crowding_tags', [])),
        industry=None if value.get('industry') is None else str(value['industry']),
        cycle_sector=None if value.get('cycle_sector') is None else str(value['cycle_sector']),
    )
