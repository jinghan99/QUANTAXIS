"""Version-bound, deterministic research scan; consumes inputs and returns results."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from datetime import date
import json
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd

from .contracts import (
    CandidateResult, InputUnavailable, MarketInput, RunContext, ScanResult,
    StockInput, identity, number,
)
from .parameters import FunnelParameters
from .scoring import (
    RuleCore, compute_future_up_score, estimate_components_from_context,
    fundamental_score, macro_score, market_risk, profile_from_bars,
    sector_score, technical_score,
)


class FunnelScanner:
    """No order/account effects. An evidence-complete scan is still research-only."""

    def __init__(self, parameters: FunnelParameters | None = None, *, indicators: Any = None,
                 technical_window: int | None = None, technical_minimum_bars: int = 200,
                 profile_mode: str = 'computed'):
        self.parameters = parameters if parameters is not None else FunnelParameters.load()
        self.rules = RuleCore(self.parameters)
        self.indicators = indicators
        self.technical_window = technical_window
        self.technical_minimum_bars = int(technical_minimum_bars)
        if profile_mode not in ('computed', 'neutral'):
            raise ValueError('profile_mode must be computed or neutral')
        self.profile_mode = profile_mode

    def _validate_market(self, market: MarketInput, context: RunContext) -> None:
        market.evidence.validate(context, "market")
        if market.phase not in self.parameters.rules["cycle_sectors"]:
            raise InputUnavailable("macro: observed cycle phase unavailable")
        number(market.fear_greed_index, "fear_greed_index", 0, 100)
        number(market.index_close, "index_close", 1e-9)
        number(market.index_ma20, "index_ma20", 1e-9)
        number(market.sector_coverage, "sector_coverage", 0, 1)
        if type(market.sector_gate_active) is not bool or type(market.sector_sample_count) is not int:
            raise InputUnavailable("sector gate: explicit activity and sample count required")
        p = self.parameters.resolved
        if p["sector_gate_enable"]:
            if (not market.sector_gate_active or not market.allowed_sectors
                    or market.sector_coverage < p["sector_gate_min_coverage"]
                    or market.sector_sample_count < p["sector_gate_min_count"]):
                raise InputUnavailable("sector gate: insufficient universe coverage or allowed sectors")
            if len(set(market.allowed_sectors)) != len(market.allowed_sectors):
                raise InputUnavailable("sector gate: duplicate allowed sectors")

    def _validate_stock(self, stock: StockInput, context: RunContext) -> pd.DataFrame:
        identity(stock.security_id)
        if not stock.name.strip() or not stock.sector.strip():
            raise InputUnavailable("security name and evidenced sector required")
        if type(stock.is_st) is not bool or type(stock.suspended) is not bool:
            raise InputUnavailable("explicit ST and suspension state required")
        if type(stock.minimum_lot) is not int or stock.minimum_lot <= 0:
            raise InputUnavailable("minimum trading lot required")
        if type(stock.listed_date) is not date or stock.listed_date > context.as_of_date:
            raise InputUnavailable("listing identity not known as-of")
        stock.raw_evidence.validate(context, "raw_quote")
        number(stock.raw_close, "raw_close", 1e-9)
        number(stock.raw_previous_close, "raw_previous_close", 1e-9)
        number(stock.amount_yuan, "amount_yuan", 0)
        low = number(stock.raw_low_limit, "raw_low_limit", 1e-9)
        high = number(stock.raw_high_limit, "raw_high_limit", low)
        if not low <= stock.raw_close <= high:
            raise InputUnavailable("raw price outside evidenced price limits")
        if stock.sector_input is None:
            raise InputUnavailable("sector flow/membership evidence unavailable")
        sector = stock.sector_input
        sector.evidence.validate(context, "sector_flow")
        # Membership snapshots may lag one session; the observed date is retained
        # in evidence and a bounded staleness window prevents reusing old membership.
        sector.membership_evidence.validate(context, "sector_membership", current=False)
        if (context.as_of_date - sector.membership_evidence.observed_date).days > 7:
            raise InputUnavailable("sector membership older than 7 days")
        if "proxy" in sector.evidence.source.lower():
            raise InputUnavailable("sector: proxy flow is unsupported by this snapshot")
        for label in ("stock_flow_score", "board_flow_score"):
            number(getattr(sector, label), label, 0, 100)
        for label in ("net_inflow_yi", "board_net_inflow_yi", "board_net_ratio_pct"):
            number(getattr(sector, label), label)
        number(sector.volume_ratio, "volume_ratio", 0)
        if stock.fundamental is None:
            raise InputUnavailable("fundamental PIT evidence unavailable")
        fin = stock.fundamental
        fin.evidence.validate(context, "fundamental", current=False)
        if type(fin.report_period) is not date or fin.report_period > fin.evidence.observed_date:
            raise InputUnavailable("financial report period exceeds observation date")
        if fin.pe_quality not in {"verified", "ttm_verified", "reported"} or fin.pb_quality != "verified":
            raise InputUnavailable("valuation units/provenance not verified")
        for label in ("pe", "pb", "revenue_growth_pct", "profit_growth_pct", "roe_pct",
                      "debt_ratio_pct", "northbound_ratio_pct", "dividend_yield_pct",
                      "turnover_ratio_pct", "float_market_value_yi"):
            number(getattr(fin, label), label)
        if stock.probability is None:
            raise InputUnavailable("version-bound model/calibration snapshot unavailable")
        model = stock.probability
        model.evidence.validate(context, "probability")
        if (not model.model_version.strip() or not model.calibration_version.strip()
                or model.parameter_hash != self.parameters.hash
                or type(model.training_end_date) is not date or model.training_end_date >= context.as_of_date
                or "proxy" in model.evidence.source.lower()):
            raise InputUnavailable("model version, PIT training boundary or parameter binding invalid")
        number(model.raw_probability, "raw_probability", 0, 1)
        number(model.calibrated_probability, "calibrated_probability", 0, 1)
        if stock.overlay is None:
            raise InputUnavailable("special overlay applicability/evidence unavailable")
        overlay = stock.overlay
        overlay.evidence.validate(context, "special_overlay")
        if any(type(value) is not bool for value in (overlay.applicable, overlay.buy_ready, overlay.sell)):
            raise InputUnavailable("special overlay: explicit boolean flags required")
        if overlay.applicable:
            number(overlay.score, "special_score", 0, 100)
            number(overlay.weight, "special_weight", 0, 1)
        elif overlay.buy_ready or overlay.sell or overlay.score is not None or overlay.weight is not None:
            raise InputUnavailable("special overlay: contradictory non-applicability")
        return stock.validate_bars(context, self.rules.qfq_max_adjacent_close_ratio)

    def run(self, context: RunContext, market: MarketInput | None, stocks: Sequence[StockInput],
            *, cancelled: Callable[[], bool] | None = None,
            progress: Callable[[int, int, CandidateResult], None] | None = None,
            amount_floor_yi: float | None = None) -> ScanResult:
        result = ScanResult(
            "failed", context.run_id, context.strategy_id, context.environment, str(context.as_of_date),
            context.decision_time.isoformat(), context.universe_version,
            self.parameters.version, self.parameters.hash, self.parameters.source_commit, [],
        )
        try:
            context.validate()
            if market is None:
                raise InputUnavailable("market and board preflight unavailable")
            self._validate_market(market, context)
            ids = [stock.security_id for stock in stocks]
            if len(set(ids)) != len(ids):
                raise InputUnavailable("duplicate securities in input universe")
            if not stocks:
                raise InputUnavailable("empty stock universe")
            if amount_floor_yi is None:
                amount_floor = max(self.rules.liq_min_amount_yi, float(np.quantile(
                    [number(stock.amount_yuan, "amount_yuan", 0) / 1e8 for stock in stocks],
                    self.rules.liq_amount_quantile,
                )))
            else:
                amount_floor = number(amount_floor_yi, "amount_floor_yi", 0)
        except InputUnavailable as exc:
            result.status = "unavailable"
            result.errors.append(str(exc))
            return result
        risk = market_risk(market, self.parameters)
        bars_by_id: dict[str, pd.DataFrame] = {}
        for stock in stocks:
            if cancelled is not None and cancelled():
                result.status = "cancelled"
                result.errors.append("cancelled before scan completion; results not admitted")
                for candidate in result.candidates:
                    candidate.signal, candidate.capacity_pass = "skip", False
                return result
            try:
                frame = self._validate_stock(stock, context)
                candidate = self._score(stock, context, market, frame, risk, amount_floor)
                bars_by_id[stock.security_id] = frame
            except InputUnavailable as exc:
                candidate = CandidateResult(stock.security_id, stock.name, stock.sector,
                                            "unavailable", reasons=[str(exc)])
            result.candidates.append(candidate)
            if progress is not None:
                progress(len(result.candidates), len(stocks), candidate)
        self._capacity(result.candidates, bars_by_id)
        result.candidates.sort(key=self._sort_key)
        unavailable = sum(candidate.status != "evaluated" for candidate in result.candidates)
        result.status = "unavailable" if unavailable == len(stocks) else "partial" if unavailable else "completed"
        return result

    def _score(self, stock: StockInput, context: RunContext, market: MarketInput, frame: pd.DataFrame,
               risk: tuple[str, float, float], amount_floor: float) -> CandidateResult:
        core = self.rules
        risk_level, risk_penalty, pct_vs_ma20 = risk
        result = CandidateResult(stock.security_id, stock.name, stock.sector, "evaluated")
        amount = stock.amount_yuan / 1e8
        pct_change = (stock.raw_close / stock.raw_previous_close - 1) * 100
        if (stock.is_st or stock.suspended or stock.raw_close < self.parameters.rules["red_lines"]["min_price"]
                or stock.fundamental.pe > self.parameters.rules["red_lines"]["max_pe"]
                or Decimal(str(stock.raw_close)) * stock.minimum_lot > context.budget_yuan):
            result.reasons.append("red_line: ST/suspension/price/PE/research budget")
            return result
        if stock.raw_close <= stock.raw_low_limit:
            result.reasons.append("execution_constraint: at lower price limit")
            return result
        technical_frame = (frame if self.technical_window is None
                           else frame.tail(int(self.technical_window)))
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.profile_mode == 'neutral':
                profile = {'type': 'mixed', 'profile_type': 'mixed',
                           'w_trend': 0.5, 'w_reversion': 0.5, 'trend_score': 0.5}
            else:
                profile = profile_from_bars(technical_frame, self.indicators)
            technical, technical_reason, details = technical_score(
                technical_frame, profile, self.indicators,
                minimum_bars=self.technical_minimum_bars)
        try:
            json.dumps(details, allow_nan=False)
        except ValueError as exc:
            raise InputUnavailable("technical: nonfinite indicator result") from exc
        result.profile_type = profile["type"]
        macro, macro_reason = macro_score(stock.cycle_sector, market, self.parameters.rules,
                                          industry=stock.industry)
        sector, sector_reason = sector_score(stock.sector_input)
        fundamental, fundamental_reason = fundamental_score(stock.fundamental, amount)
        bucket = core._derive_profile_bucket(profile["type"], stock.sector,
                                            self.parameters.rules["cycle_sectors"][market.phase])
        weights = core._effective_weights(risk_level)
        bias = core._profile_weight_overrides(bucket)
        weights = {key: weights[key] * bias[key] for key in weights}
        total_weight = sum(weights.values())
        weights = {key: value / total_weight for key, value in weights.items()}
        thresholds = core._profile_layer_thresholds(core._effective_layer_thresholds(risk_level), bucket)
        volume_ratio = stock.sector_input.volume_ratio
        future_context = estimate_components_from_context(profile["type"], pct_change, volume_ratio,
                                                          adx=float(details["adx"]))
        future = compute_future_up_score(
            stock.probability.calibrated_probability,
            future_context["sector_strength"] * 0.55 + sector * 0.45,
            future_context["money_strength"] * 0.35 + sector * 0.25 + technical * 0.40,
            future_context["tech_timing"] * 0.6 + technical * 0.4,
            future_context["risk_penalty"],
        )
        probability = future["future_up_score"]
        liquidity_penalty, liquidity_reasons = core._calc_liquidity_penalty(
            amount_yi=amount, amount_floor_yi=amount_floor, vol_ratio=volume_ratio,
            net_inflow_yi=stock.sector_input.net_inflow_yi,
        )
        if core.liq_hard_gate_enable and core.liq_gate_mode == "hard" and liquidity_reasons:
            result.reasons.extend(["liquidity_hard_gate", *liquidity_reasons])
            return result
        liquidity = core._calc_liquidity_score(amount_yi=amount, amount_floor_yi=amount_floor,
                                              vol_ratio=volume_ratio, liquidity_penalty=liquidity_penalty)
        potential, potential_details = core._calc_potential_score(
            sector_score=sector, future_up_score=probability, fundamental_score=fundamental,
            money_strength=future["money_strength"], liquidity_score=liquidity,
            pct_change=pct_change, risk_penalty=future_context["risk_penalty"],
        )
        potential_ok, potential_reasons = core._potential_watch_gate(
            potential_score=potential, sector_score=sector, fundamental_score=fundamental,
            future_up_score=probability, liquidity_score=liquidity, technical_score=technical,
        )
        weighted = macro * weights["macro"] + sector * weights["sector"] + fundamental * weights["fundamental"] + technical * weights["technical"]
        total = max(0, weighted * 0.78 + probability * 0.22 - risk_penalty)
        overlay = stock.overlay
        if overlay.applicable:
            total = max(0.0, min(100.0, total * (1 - overlay.weight) + overlay.score * overlay.weight))
        sector_penalty, sector_reasons = core._calc_sector_gate_adjustment(
            stock.sector, set(market.allowed_sectors), market.sector_gate_active)
        total = max(0.0, min(100.0, total - liquidity_penalty - sector_penalty))
        layers = sum((macro >= thresholds["macro"], sector >= thresholds["sector"],
                      fundamental >= thresholds["fund"], technical >= thresholds["tech"]))
        layer_penalty = min(core.layer_penalty_cap, (4 - layers) * core.layer_miss_penalty) if core.layer_gate_mode in ("soft", "mixed") else 0.0
        total = max(0.0, total - layer_penalty)
        active = core.regime_thresholds[risk_level]
        tech_buy = technical >= thresholds["tech"]
        tech_watch = technical >= max(0, thresholds["tech"] - active["watch_tech_relax"])
        buy_gate = tech_buy and layers >= active["buy_layers"] and not liquidity_reasons
        watch_gate = tech_watch and layers >= active["watch_layers"]
        sector_block = market.sector_gate_active and stock.sector not in market.allowed_sectors and core.sector_gate_mode in ("hard", "mixed")
        buy_gate = buy_gate and not sector_block
        watch_gate = watch_gate and not (sector_block and core.sector_gate_mode == "hard")
        rescue_buy = probability >= core.buy_rescue_score or overlay.buy_ready
        rescue_watch = probability >= core.watch_rescue_score or rescue_buy
        signal, eligibility = core._decide_signal(
            total_score=total, effective_buy_score=active["buy_score"], effective_watch_score=active["watch_score"],
            hard_buy_gate_ok=buy_gate, hard_watch_gate_ok=watch_gate,
            buy_rescue_ready=rescue_buy, watch_rescue_ready=rescue_watch,
            sector_buy_blocked=sector_block, special_sell=overlay.sell,
            potential_score=potential, potential_watch_gate_ok=potential_ok,
            potential_watch_threshold=core.potential_watch_threshold,
        )
        near_limit = core.near_limit_up_low <= pct_change < core.limit_up_threshold
        at_limit = stock.raw_close >= stock.raw_high_limit
        watch_only = near_limit or at_limit
        if watch_only and signal == "buy":
            signal, eligibility = "watch", "price_limit_watch_only"
        execution = core._calc_execution_score(
            amount_yi=amount, amount_floor_yi=amount_floor, vol_ratio=volume_ratio, pct_change=pct_change,
            liquidity_penalty=liquidity_penalty, sector_gate_penalty=sector_penalty,
            chase_penalty_multiplier=2.0 if watch_only else 1.0,
        )
        rank = core._clip_score(core._clip_score(weighted) * 0.55 + core._clip_score(probability) * 0.30 + execution * 0.15)
        result.signal = signal
        result.reasons = [eligibility, macro_reason, sector_reason, fundamental_reason, technical_reason,
                          *liquidity_reasons, *sector_reasons]
        result.scores = dict(macro=macro, sector=sector, fundamental=fundamental, technical=technical,
                             total=round(total, 4), probability=probability, execution=execution,
                             final_rank=rank, potential=potential)
        result.details = dict(
            technical=details, profile=profile, profile_bucket=bucket, weights=weights,
            thresholds=thresholds, active_thresholds=active, layers_passed=layers,
            liquidity_penalty=liquidity_penalty, sector_penalty=sector_penalty,
            layer_penalty=layer_penalty, potential=potential_details, potential_gate_reasons=potential_reasons,
            research_budget_yuan=str(context.budget_yuan), amount_yi=amount,
            raw_close=stock.raw_close, pct_change=pct_change, risk_level=risk_level,
            risk_penalty=risk_penalty, index_pct_vs_ma20=pct_vs_ma20,
            adjusted_price_plan={key: details[key] for key in ("entry_price", "stop_loss", "target_price")},
            price_plan_adjustment="qfq", executable_price_plan=False,
            adjustment_anchor=str(stock.adjustment_anchor), adjustment_method=stock.adjustment_method,
            evidence={key: {**asdict(value), "observed_date": str(value.observed_date), "available_at": value.available_at.isoformat()}
                      for key, value in dict(raw=stock.raw_evidence, qfq=stock.qfq_evidence,
                                            sector=stock.sector_input.evidence, membership=stock.sector_input.membership_evidence,
                                            fundamental=stock.fundamental.evidence, probability=stock.probability.evidence,
                                            special_overlay=stock.overlay.evidence).items()},
            model_version=stock.probability.model_version, calibration_version=stock.probability.calibration_version,
            crowding_tags=list(stock.crowding_tags),
            market_phase=market.phase, industry=stock.industry, cycle_sector=stock.cycle_sector,
        )
        return result

    @staticmethod
    def _sort_key(candidate: CandidateResult) -> tuple:
        return (-candidate.scores.get("final_rank", 0), -candidate.scores.get("total", 0),
                -candidate.scores.get("probability", 0), candidate.security_id)

    def _capacity(self, candidates: list[CandidateResult], bars: dict[str, pd.DataFrame]) -> None:
        core = self.rules
        active = sorted((c for c in candidates if c.signal in ("buy", "watch")), key=self._sort_key)
        keepers: list[CandidateResult] = []
        correlation_candidates = [] if core.correlation_threshold >= 0.999 else active[:core.correlation_top_n]
        for candidate in [c for c in correlation_candidates if c.signal == "buy"]:
            returns = bars[candidate.security_id].close.pct_change().tail(core.correlation_lookback)
            for keeper in keepers:
                previous = bars[keeper.security_id].close.pct_change().tail(core.correlation_lookback)
                aligned = pd.concat([returns, previous], axis=1).dropna()
                if len(aligned) < 20:
                    raise InputUnavailable("correlation: insufficient aligned return coverage")
                corr = aligned.iloc[:, 0].corr(aligned.iloc[:, 1])
                if not np.isfinite(corr):
                    candidate.signal = "skip"
                    candidate.reasons.append("correlation_unavailable")
                    break
                if abs(corr) >= core.correlation_threshold:
                    candidate.signal = "watch"
                    candidate.reasons.append(f"correlation_downgraded:{keeper.security_id}:{corr:.4f}")
                    break
            else:
                keepers.append(candidate)
        total_kept = 0
        counts = {signal: Counter() for signal in ("buy", "watch")}
        sectors = {signal: Counter() for signal in ("buy", "watch")}
        profiles = {signal: Counter() for signal in ("buy", "watch")}
        tags = {signal: Counter() for signal in ("buy", "watch")}
        deferred: list[CandidateResult] = []

        def take(candidate: CandidateResult) -> str | None:
            nonlocal total_kept
            signal = candidate.signal
            tag_list = candidate.details["crowding_tags"]
            limit = core.pending_pool_buy_limit if signal == "buy" else core.pending_pool_watch_limit
            reason = ("total_limit" if total_kept >= core.pending_pool_total_limit else
                      f"{signal}_limit" if counts[signal]["count"] >= limit else
                      f"sector_limit:{candidate.sector}" if sectors[signal][candidate.sector] >= core.per_sector_limit else
                      f"profile_limit:{candidate.profile_type}" if profiles[signal][candidate.profile_type] >= core.per_profile_limit else None)
            if reason is None and core.crowding_tag_limit_enabled:
                reason = next((f"crowding_limit:{tag}" for tag in tag_list if tags[signal][tag] >= core.per_crowding_tag_limit), None)
            if reason:
                return reason
            total_kept += 1
            counts[signal]["count"] += 1
            sectors[signal][candidate.sector] += 1
            profiles[signal][candidate.profile_type] += 1
            tags[signal].update(tag_list)
            candidate.capacity_pass = True
            return None

        for candidate in [c for c in active if c.signal == "buy"]:
            reason = take(candidate)
            if reason is not None:
                candidate.reasons.append(f"capacity:{reason}")
                if reason.startswith(("sector_limit:", "profile_limit:", "crowding_limit:")):
                    candidate.signal = "skip"
                else:
                    candidate.signal = "watch"
                    deferred.append(candidate)
        deferred_ids = {id(c) for c in deferred}
        native = sorted((c for c in active if c.signal == "watch" and id(c) not in deferred_ids),
                        key=lambda c: (-c.scores["potential"], *self._sort_key(c)))
        for candidate in native + sorted(deferred, key=self._sort_key):
            reason = take(candidate)
            if reason is not None:
                candidate.signal = "skip"
                candidate.reasons.append(f"capacity:{reason}")
