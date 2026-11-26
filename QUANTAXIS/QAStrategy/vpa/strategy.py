"""Single-security pure analysis entry; no fetcher, account, scheduler or writes."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date

import numpy as np
import pandas as pd

from .contracts import AnalysisResult, InputUnavailable, RunContext, StockInput
from .features import calculate_features, prepare_bars
from .forecast import build_alerts, forecast_horizons
from .parameters import VPAParameters
from .rules import advance_events, confirmed_pivots, observe_events, structure_at, summarize_outlook


class VPAStrategy:
    def __init__(self, parameters: VPAParameters) -> None:
        if not isinstance(parameters, VPAParameters):
            raise InputUnavailable("explicit validated VPAParameters required")
        self.parameters = parameters

    def analyze(self, context: RunContext, stock: StockInput) -> AnalysisResult:
        """Return unavailable on evidence failures; propagate unexpected programming errors."""
        p = self.parameters
        result = AnalysisResult(
            status="unavailable", run_id=context.run_id if isinstance(context.run_id, str) else None,
            security_id=stock.security_id if isinstance(stock.security_id, str) else None,
            as_of_date=context.as_of_date if type(context.as_of_date) is date else None,
            parameter_version=p.version, parameter_hash=p.hash,
        )
        try:
            bars = prepare_bars(context, stock, p)
            features = calculate_features(bars, p)
            last = features.iloc[-1]
            required = ("relative_volume", "relative_spread", "relative_body", "atr")
            if not all(np.isfinite(float(last[key])) for key in required) or last["atr"] <= 0:
                raise InputUnavailable("trailing volume/spread/ATR baselines unavailable")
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
            forecast = forecast_horizons(features, result.events, p, final_index)
            result.outlook["horizon_forecasts"] = forecast["horizons"]
            result.outlook["probability"] = forecast["probability"]
            result.outlook["forecast"] = forecast
            result.outlook["alerts"] = build_alerts(result.events, result.structure, forecast,
                                                    last, final_index, p)
            result.outlook["validation_status"] = forecast["validation_status"]
            result.features = {key: (value if pd.notna(value) else None) for key, value in last.items()}
            result.metadata = {
                "environment": context.environment, "strategy_id": context.strategy_id,
                "code_version": context.code_version, "decision_time": context.decision_time,
                "calendar_evidence": asdict(context.calendar_evidence),
                "raw_evidence": asdict(stock.raw_evidence), "qfq_evidence": asdict(stock.qfq_evidence),
                "actions_evidence": asdict(stock.actions_evidence), "adjustment": asdict(stock.adjustment),
                "date_window": [bars.iloc[0]["date"], bars.iloc[-1]["date"]],
                "bar_count": len(bars), "input_volume_unit": stock.volume_unit,
                "feature_volume_unit": "shares", "price_unit": "CNY", "amount_unit": "CNY",
                "benchmark": None, "fees": None, "slippage": None,
                "execution_constraints": "not_modeled_no_orders_or_position_sizing",
                "unsupported": ["tick_volume_at_price", "aggressor_delta", "order_flow",
                                "institutional_identity", "intraday_multi_timeframe"],
                "approximations": ["volume_at_price_uniform_within_daily_ohlc_range",
                                   "weekly_timeframe_aggregated_from_completed_daily_bars"],
                "risk_flags": ["single_price_bar"] if bool(last["single_price_bar"]) else [],
                "market_validation": "retrospective_empirical_only_not_out_of_sample_calibrated",
                "evaluation_only_no_backtest": True,
            }
            missing_zones = [name for name in ("support", "resistance") if result.structure[name] is None]
            result.status = "partial" if missing_zones else "completed"
            result.metadata["unavailable_components"] = missing_zones
            # Catch serialization defects before presenting an apparently successful result.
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
