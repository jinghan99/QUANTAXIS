"""Read and validate an explicit snapshot; never resolve or update a database version."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from .contracts import InputUnavailable, number

SNAPSHOT_PATH = Path(__file__).with_name("parameters_v1.json")
LAYERS = {"macro", "sector", "fundamental", "technical"}
REQUIRED_FIELDS = set("""
buy_score buy_layers watch_score watch_layers watch_tech_relax layer_macro layer_sector
layer_fund layer_tech threshold_source regime_thresholds weights sector_gate_enable
sector_gate_mode sector_gate_top_k sector_gate_min_strength sector_gate_min_coverage
sector_gate_min_count sector_gate_penalty sector_gate_bonus liq_hard_gate_enable liq_gate_mode
liq_min_amount_yi liq_amount_quantile liq_min_vol_ratio liq_min_net_inflow_yi
liq_amount_penalty_max liq_volume_penalty_max liq_flow_penalty_max potential_score_enable
potential_watch_threshold potential_min_sector_score potential_min_fundamental_score
potential_min_future_up_score potential_min_technical_score potential_min_liquidity_score
potential_watch_min_amount_yi potential_weights money_factor valuation_factor layer_gate_mode
layer_miss_penalty layer_penalty_cap buy_rescue_score watch_rescue_score pending_pool_total_limit
pending_pool_buy_limit pending_pool_watch_limit per_sector_limit per_profile_limit
candidate_warn_threshold correlation_top_n correlation_threshold correlation_lookback
crowding_tag_limit_enabled per_crowding_tag_limit limit_up_threshold limit_up_amount_threshold
near_limit_up_low suspended_pct_change_threshold suspended_amount_threshold production_web_scan
research_replay qfq_max_adjacent_close_ratio danger_threshold danger_penalty warning_threshold warning_penalty
""".split())


def parameter_hash(resolved: dict[str, Any], rules: dict[str, Any]) -> str:
    payload = json.dumps({"resolved": resolved, "rules": rules}, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def _weights(values: dict[str, float], keys: set[str], label: str) -> None:
    if not isinstance(values, dict) or set(values) != keys:
        raise InputUnavailable(f"parameters: {label} keys invalid")
    total = sum(number(value, label, 0, 1) for value in values.values())
    if abs(total - 1) > 1e-9:
        raise InputUnavailable(f"parameters: {label} must sum to one")


def _validate(resolved: dict[str, Any], rules: dict[str, Any]) -> None:
    if not isinstance(resolved, dict) or set(resolved) != REQUIRED_FIELDS:
        raise InputUnavailable("parameters: complete explicit resolved fields required")
    for key, value in resolved.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number(value, key)
    for key in ("buy_layers", "watch_layers"):
        if type(resolved[key]) is not int or not 1 <= resolved[key] <= 4:
            raise InputUnavailable(f"parameters: invalid {key}")
    for key in ("pending_pool_total_limit", "pending_pool_buy_limit", "pending_pool_watch_limit",
                "per_sector_limit", "per_profile_limit", "correlation_top_n", "correlation_lookback",
                "sector_gate_top_k", "sector_gate_min_count", "per_crowding_tag_limit"):
        if type(resolved[key]) is not int or resolved[key] < 0:
            raise InputUnavailable(f"parameters: invalid {key}")
    if resolved["correlation_lookback"] < 20:
        raise InputUnavailable("parameters: correlation needs at least 20 returns")
    for key in ("sector_gate_enable", "liq_hard_gate_enable", "potential_score_enable",
                "crowding_tag_limit_enabled", "production_web_scan", "research_replay"):
        if type(resolved[key]) is not bool:
            raise InputUnavailable(f"parameters: invalid boolean {key}")
    for key in ("layer_gate_mode", "liq_gate_mode", "sector_gate_mode"):
        if resolved[key] not in ("soft", "mixed", "hard"):
            raise InputUnavailable(f"parameters: invalid {key}")
    _weights(resolved["weights"], LAYERS, "weights")
    _weights(resolved["potential_weights"], {"sector", "future_up", "fundamental", "money_strength", "liquidity"}, "potential_weights")
    if set(resolved["regime_thresholds"]) != {"normal", "warning", "danger"}:
        raise InputUnavailable("parameters: all three market regimes required")
    for value in resolved["regime_thresholds"].values():
        if set(value) != {"buy_score", "watch_score", "buy_layers", "watch_layers", "watch_tech_relax"}:
            raise InputUnavailable("parameters: incomplete regime thresholds")
        for key in ("buy_score", "watch_score", "watch_tech_relax"):
            number(value[key], key, 0, 100)
        for key in ("buy_layers", "watch_layers"):
            if type(value[key]) is not int or not 1 <= value[key] <= 4:
                raise InputUnavailable("parameters: invalid regime layer count")
        if value["buy_score"] < value["watch_score"]:
            raise InputUnavailable("parameters: BUY threshold below WATCH")
    for key in ("liq_min_amount_yi", "liq_min_vol_ratio", "qfq_max_adjacent_close_ratio"):
        number(resolved[key], key, 1e-9)
    for key in ("liq_amount_quantile", "sector_gate_min_coverage", "correlation_threshold"):
        number(resolved[key], key, 0, 1)
    if resolved["money_factor"]["enable"] or resolved["valuation_factor"]["stage"] != "shadow":
        raise InputUnavailable("unsupported parameter policy: only frozen display/shadow factors supported")
    if set(rules) != {"cycle_sectors", "risk_weights", "risk_layer_thresholds", "fg_risk_map", "red_lines"}:
        raise InputUnavailable("parameters: source rule constants missing")
    for regime in ("normal", "warning", "danger"):
        _weights(rules["risk_weights"][regime], LAYERS, "risk_weights")
        layer = rules["risk_layer_thresholds"][regime]
        if set(layer) != {"macro", "sector", "fund", "tech"}:
            raise InputUnavailable("parameters: incomplete risk layer thresholds")
        for value in layer.values():
            number(value, "risk layer threshold", 0, 100)


@dataclass(frozen=True)
class FunnelParameters:
    """Snapshot access returns copies so concurrent runs cannot mutate shared rules."""
    _payload_json: str

    @classmethod
    def load(cls, path: str | Path = SNAPSHOT_PATH) -> FunnelParameters:
        return cls.from_mapping(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_mapping(cls, payload: dict[str, Any]) -> FunnelParameters:
        data = deepcopy(payload)
        if data.get("schema_version") != 1 or data.get("mode") != "research":
            raise InputUnavailable("parameters: research schema_version=1 required")
        for key in ("parameter_version", "source_version_id", "source_commit"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                raise InputUnavailable(f"parameters: missing {key}")
        _validate(data["resolved"], data["rules"])
        actual = parameter_hash(data["resolved"], data["rules"])
        if actual != data.get("effective_parameter_hash"):
            raise InputUnavailable("parameters: snapshot hash mismatch")
        return cls(json.dumps(data, ensure_ascii=False, allow_nan=False))

    @property
    def snapshot(self) -> dict[str, Any]:
        return json.loads(self._payload_json)

    @property
    def resolved(self) -> dict[str, Any]:
        return self.snapshot["resolved"]

    @property
    def rules(self) -> dict[str, Any]:
        return self.snapshot["rules"]

    @property
    def version(self) -> str:
        return self.snapshot["parameter_version"]

    @property
    def hash(self) -> str:
        return self.snapshot["effective_parameter_hash"]

    @property
    def source_commit(self) -> str:
        return self.snapshot["source_commit"]
