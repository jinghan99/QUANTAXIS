"""60-minute VPA analysis: bar-level events, no daily forecast calibration."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date

import numpy as np
import pandas as pd

from .contracts import AnalysisResult, InputUnavailable, RunContext
from .features import calculate_features
from .forecast import build_alerts
from .parameters import VPAParameters
from .rules import advance_events, confirmed_pivots, observe_events, structure_at, summarize_outlook


def analyze_intraday(context: RunContext, bars: pd.DataFrame,
                     parameters: VPAParameters) -> AnalysisResult:
    """Analyze a prepared 60-minute frame; horizon probabilities stay uncalibrated."""
    p = parameters
    result = AnalysisResult(
        status="unavailable", run_id=context.run_id if isinstance(context.run_id, str) else None,
        security_id=bars.iloc[-1]["security_id"] if len(bars) else None,
        as_of_date=context.as_of_date if type(context.as_of_date) is date else None,
        parameter_version=p.version, parameter_hash=p.hash,
    )
    try:
        features = calculate_features(bars, p)
        last = features.iloc[-1]
        required = ("relative_volume", "relative_spread", "relative_body", "atr")
        if not all(np.isfinite(float(last[key])) for key in required) or last["atr"] <= 0:
            raise InputUnavailable("intraday trailing volume/spread/ATR baselines unavailable")
        pivots = confirmed_pivots(features, p)
        for index in range(p.normalization_window, len(features)):
            row = features.iloc[index]
            advance_events(result.events, row, index, p)
            if not all(pd.notna(row[key]) and np.isfinite(float(row[key])) for key in required):
                continue
            structure = structure_at(features, pivots, index, p)
            result.events.extend(observe_events(row, structure, index, p, result.events, features))
        final_index = len(features) - 1
        result.structure = structure_at(features, pivots, final_index, p,
                                        include_weekly=True, include_profile=True)
        start = features.iloc[max(0, len(features) - p.event_lookback)]["date"]
        result.outlook = summarize_outlook(result.events, result.structure, last, start, p)
        forecast = {"status": "unsupported", "reason": "intraday_horizons_not_calibrated",
                    "horizons": {}, "probability": None,
                    "validation_status": "intraday_not_calibrated"}
        result.outlook["horizon_forecasts"] = {}
        result.outlook["probability"] = None
        result.outlook["forecast"] = forecast
        result.outlook["alerts"] = build_alerts(result.events, result.structure, forecast,
                                                last, final_index, p)
        result.outlook["validation_status"] = "intraday_not_calibrated"
        result.features = {key: (value if pd.notna(value) else None) for key, value in last.items()}
        result.metadata = {
            "environment": context.environment, "strategy_id": context.strategy_id,
            "code_version": context.code_version, "decision_time": context.decision_time,
            "calendar_evidence": asdict(context.calendar_evidence),
            "date_window": [features.iloc[0]["date"].isoformat(),
                            features.iloc[-1]["date"].isoformat()],
            "bar_count": len(bars), "timeframe": "60min",
            "feature_volume_unit": "shares", "price_unit": "CNY", "amount_unit": "CNY",
            "price_basis": "daily_qfq_factor_applied",
            "execution_constraints": "not_modeled_no_orders_or_position_sizing",
            "unsupported": ["daily_forecast_horizons", "daily_calendar_sessions",
                            "tick_volume_at_price", "aggressor_delta", "order_flow",
                            "institutional_identity"],
            "approximations": ["hourly_volume_at_price_uniform_within_bar_range",
                               "weekly_context_aggregated_from_hourly_bars"],
            "risk_flags": ["single_price_bar"] if bool(last["single_price_bar"]) else [],
            "market_validation": "intraday_event_research_not_calibrated",
            "evaluation_only_no_backtest": True,
        }
        missing_zones = [name for name in ("support", "resistance")
                         if result.structure[name] is None]
        result.status = "partial" if missing_zones else "completed"
        result.metadata["unavailable_components"] = missing_zones
        result.to_dict()
    except InputUnavailable as exc:
        result.status = "unavailable"
        result.errors.append(str(exc))
        result.features.clear()
        result.structure.clear()
        result.events.clear()
        result.outlook.clear()
        result.metadata.clear()
    return result
