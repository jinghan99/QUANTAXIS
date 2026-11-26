"""P0 parameter baseline tests.

These tests freeze the source runtime ``funnel_params.json`` and require the
active QUANTAXIS snapshot to match it. They are read-only: no database,
network, service or strategy run is touched.

If either snapshot changes, the diff report must be regenerated deliberately;
a silent parameter drift fails this test.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
FUNNEL_DIR = ROOT / 'QUANTAXIS' / 'QAStrategy' / 'funnel'
SOURCE_SNAPSHOT = FUNNEL_DIR / 'parameters_source_v1.json'
CURRENT_SNAPSHOT = FUNNEL_DIR / 'parameters_v1.json'
DIFF_REPORT = FUNNEL_DIR / 'parameter_diff_v1.json'

SOURCE_FILE_SHA256 = '7d6fc0efd8cc9e1353274672a704b0c61cf4c542110ad7f7c5ecda166feefb8b'


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def _canonical_sha256(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                         separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _add(differences: list[dict], path: str, source, current, impact: str) -> None:
    if source != current:
        differences.append({'path': path, 'source': source, 'current': current,
                            'impact': impact})


def _compare(source: dict, current: dict) -> list[dict]:
    """Reproduce the P0 difference set without importing QUANTAXIS."""
    r = current['resolved']
    differences: list[dict] = []

    ft = source['funnel_thresholds']
    for key in ('buy_score', 'buy_layers', 'watch_score', 'watch_layers',
                'watch_tech_relax', 'layer_macro', 'layer_sector', 'layer_fund',
                'layer_tech'):
        _add(differences, f'funnel_thresholds.{key}', ft[key], r[key], '基础/层阈值')
    for regime in ('normal', 'warning', 'danger'):
        s = ft['regime_thresholds'][regime]
        c = r['regime_thresholds'][regime]
        for key in ('buy_score', 'watch_score', 'buy_layers', 'watch_layers',
                    'watch_tech_relax'):
            _add(differences, f'funnel_thresholds.regime_thresholds.{regime}.{key}',
                 s[key], c[key], f'{regime} 档 {key}')

    for key in ('macro', 'sector', 'fundamental', 'technical'):
        _add(differences, f'weights.{key}', source['weights'][key], r['weights'][key],
             '基础权重（有效权重优先使用 risk_weights）')

    cap = source['capacity_budget']
    for key in ('pending_pool_total_limit', 'pending_pool_buy_limit',
                'pending_pool_watch_limit', 'per_sector_limit', 'per_profile_limit',
                'candidate_warn_threshold', 'correlation_top_n',
                'correlation_threshold', 'correlation_lookback',
                'crowding_tag_limit_enabled', 'per_crowding_tag_limit'):
        _add(differences, f'capacity_budget.{key}', cap[key], r[key],
             '容量/相关性/拥挤限制')

    sector_map = {
        'enable': 'sector_gate_enable', 'mode': 'sector_gate_mode',
        'top_k': 'sector_gate_top_k', 'min_strength': 'sector_gate_min_strength',
        'min_coverage': 'sector_gate_min_coverage',
        'min_count': 'sector_gate_min_count',
        'outside_penalty': 'sector_gate_penalty',
        'inside_bonus': 'sector_gate_bonus',
    }
    for source_key, current_key in sector_map.items():
        _add(differences, f'sector_gate.{source_key}',
             source['sector_gate'][source_key], r[current_key], '板块门控')

    liquidity_map = {
        'enable': 'liq_hard_gate_enable', 'mode': 'liq_gate_mode',
        'min_amount_yi': 'liq_min_amount_yi',
        'amount_quantile': 'liq_amount_quantile',
        'min_vol_ratio': 'liq_min_vol_ratio',
        'min_net_inflow_yi': 'liq_min_net_inflow_yi',
        'amount_penalty_max': 'liq_amount_penalty_max',
        'volume_penalty_max': 'liq_volume_penalty_max',
        'flow_penalty_max': 'liq_flow_penalty_max',
    }
    for source_key, current_key in liquidity_map.items():
        _add(differences, f'liquidity_gate.{source_key}',
             source['liquidity_gate'][source_key], r[current_key], '流动性门控')

    layer_map = {
        'mode': 'layer_gate_mode', 'miss_penalty': 'layer_miss_penalty',
        'penalty_cap': 'layer_penalty_cap', 'buy_rescue_score': 'buy_rescue_score',
        'watch_rescue_score': 'watch_rescue_score',
    }
    for source_key, current_key in layer_map.items():
        _add(differences, f'layer_gate.{source_key}',
             source['layer_gate'][source_key], r[current_key], '层门与 rescue')

    limit_map = {
        'limit_up_threshold': 'limit_up_threshold',
        'limit_up_amount_threshold': 'limit_up_amount_threshold',
        'near_limit_up_low': 'near_limit_up_low',
        'suspended_pct_change_threshold': 'suspended_pct_change_threshold',
        'suspended_amount_threshold': 'suspended_amount_threshold',
    }
    for source_key, current_key in limit_map.items():
        _add(differences, f'limit_up.{source_key}',
             source['limit_up'][source_key], r[current_key], '涨跌停/停牌')

    for key in ('danger_threshold', 'danger_penalty', 'warning_threshold',
                'warning_penalty'):
        _add(differences, f'risk_penalty.{key}', source['risk_penalty'][key],
             r[key], '大盘风控')

    potential_map = {
        'enable': 'potential_score_enable',
        'watch_threshold': 'potential_watch_threshold',
        'min_sector_score': 'potential_min_sector_score',
        'min_fundamental_score': 'potential_min_fundamental_score',
        'min_future_up_score': 'potential_min_future_up_score',
        'min_technical_score': 'potential_min_technical_score',
        'min_liquidity_score': 'potential_min_liquidity_score',
        'watch_min_amount_yi': 'potential_watch_min_amount_yi',
        'weights': 'potential_weights',
    }
    for source_key, current_key in potential_map.items():
        _add(differences, f'potential_score.{source_key}',
             source['potential_score'][source_key], r[current_key], '潜力分')

    _add(differences, 'qfq_quality.max_adjacent_close_ratio',
         source['qfq_quality']['max_adjacent_close_ratio'],
         r['qfq_max_adjacent_close_ratio'], 'QFQ 质量')
    _add(differences, 'valuation_factor', source['valuation_factor'],
         r['valuation_factor'], '估值因子（shadow）')
    return differences


class ParameterBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source_snapshot = _load(SOURCE_SNAPSHOT)
        cls.current_snapshot = _load(CURRENT_SNAPSHOT)
        cls.report = _load(DIFF_REPORT)
        cls.source_config = cls.source_snapshot['config']

    def test_source_snapshot_integrity(self) -> None:
        self.assertEqual(self.source_snapshot['source_file_sha256'],
                         SOURCE_FILE_SHA256)
        self.assertEqual(self.source_snapshot['config_canonical_sha256'],
                         _canonical_sha256(self.source_config))
        self.assertEqual(self.source_snapshot['source_commit'],
                         'a17904498738c8aa7d27d1ffed7a1f5ce432e642')

    def test_source_runtime_values_are_frozen(self) -> None:
        thresholds = self.source_config['funnel_thresholds']
        self.assertEqual(thresholds['regime_thresholds']['normal']['buy_score'], 58)
        self.assertEqual(thresholds['regime_thresholds']['normal']['watch_score'], 52)
        self.assertEqual(thresholds['watch_tech_relax'], 4)
        self.assertEqual(thresholds['regime_thresholds']['danger']['buy_layers'], 4)
        self.assertEqual(self.source_config['capacity_budget']['pending_pool_total_limit'], 100)
        self.assertEqual(self.source_config['capacity_budget']['per_sector_limit'], 5)

    def test_current_runtime_values_match_source(self) -> None:
        resolved = self.current_snapshot['resolved']
        self.assertEqual(resolved['regime_thresholds']['normal']['buy_score'], 58)
        self.assertEqual(resolved['regime_thresholds']['normal']['watch_score'], 52)
        self.assertEqual(resolved['watch_tech_relax'], 4)
        self.assertEqual(resolved['regime_thresholds']['danger']['buy_layers'], 4)
        self.assertEqual(resolved['pending_pool_total_limit'], 100)
        self.assertEqual(resolved['per_sector_limit'], 5)
        self.assertEqual(resolved['per_profile_limit'], 10)
        self.assertEqual(self.current_snapshot['parameter_version'],
                         'qa_funnel_source_parity_v1')
        self.assertEqual(_compare(self.source_config, self.current_snapshot), [])

    def test_diff_report_matches_actual_snapshots(self) -> None:
        expected = _compare(self.source_config, self.current_snapshot)
        self.assertEqual(self.report['differences'], expected)
        self.assertEqual(self.report['domains_with_differences'], [])
        self.assertEqual(self.report['matching_domains'],
                         ['capacity_budget', 'funnel_thresholds', 'layer_gate',
                          'limit_up', 'liquidity_gate', 'potential_score',
                          'qfq_quality', 'risk_penalty', 'sector_gate',
                          'valuation_factor', 'weights'])

    def test_source_absent_domains_are_empty(self) -> None:
        self.assertEqual(self.current_snapshot['source_absent_domains'], [])

    def test_effective_parameter_hash_matches_resolved_and_rules(self) -> None:
        payload = {
            'resolved': self.current_snapshot['resolved'],
            'rules': self.current_snapshot['rules'],
        }
        self.assertEqual(self.current_snapshot['effective_parameter_hash'],
                         _canonical_sha256(payload))

    def test_p0_source_parity_switch_is_recorded(self) -> None:
        self.assertTrue(self.report['decision'].startswith('A:'))
        self.assertEqual(self.report['runtime_switch'], 'performed')
        self.assertEqual(self.report['differences'], [])


if __name__ == '__main__':
    unittest.main()
