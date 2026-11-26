"""Snapshot integrity and parameter policy; no source application import."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

from .support import FunnelParameters, InputUnavailable, PARAMETER_MODULE
parameter_hash = PARAMETER_MODULE.parameter_hash



class ParameterTests(unittest.TestCase):
    def test_source_parity_version_and_complete_domain_provenance(self):
        p = FunnelParameters.load()
        self.assertEqual(p.snapshot['source_version_id'], 'funnel_params_dual_momentum_flow_v3')
        self.assertEqual(p.snapshot['source_stored_hash'], '')
        self.assertEqual(p.snapshot['source_absent_domains'], [])
        self.assertEqual(p.snapshot['parameter_version'], 'qa_funnel_source_parity_v1')
        self.assertEqual(p.resolved['weights']['technical'], 0.4)
        self.assertEqual(p.resolved['watch_tech_relax'], 4)
        self.assertEqual(p.resolved['pending_pool_total_limit'], 100)
        self.assertEqual(len(p.resolved), 68)
        self.assertEqual(p.hash, parameter_hash(p.resolved, p.rules))

    def test_source_scan_561_parity_snapshot(self):
        path = Path(__file__).resolve().parents[3] / 'QUANTAXIS/QAStrategy/funnel/parameters_source_scan_561.json'
        p = FunnelParameters.load(path)
        self.assertEqual(p.version, 'source_scan_561_parity_v1')
        self.assertEqual(p.resolved['regime_thresholds']['warning']['buy_score'], 58)
        self.assertEqual(p.resolved['regime_thresholds']['warning']['watch_score'], 52)
        self.assertEqual(p.resolved['regime_thresholds']['warning']['watch_tech_relax'], 2)
        self.assertEqual(p.resolved['pending_pool_total_limit'], 50)
        self.assertEqual(p.resolved['per_profile_limit'], 4)
        self.assertEqual(p.hash, parameter_hash(p.resolved, p.rules))

    def test_complete_snapshot_and_checksum_required(self):
        base = FunnelParameters.load().snapshot
        variants = []
        changed = deepcopy(base)
        del changed['resolved']['buy_score']
        variants.append(changed)
        changed = deepcopy(base)
        changed['resolved']['buy_score'] = 99
        variants.append(changed)
        changed = deepcopy(base)
        changed['mode'] = 'production'
        variants.append(changed)
        for payload in variants:
            with self.assertRaises(InputUnavailable):
                FunnelParameters.from_mapping(payload)

    def test_snapshot_copies_do_not_mutate_future_runs(self):
        p = FunnelParameters.load()
        copied = p.resolved
        copied['buy_score'] = 100
        self.assertEqual(p.resolved['buy_score'], 52)

    def test_invalid_parameters_do_not_silently_normalize(self):
        for changes in ({'weights': dict(macro=1, sector=1, fundamental=1, technical=1)},
                        {'buy_layers': 5}, {'sector_gate_enable': 'true'},
                        {'correlation_lookback': 2}, {'liq_min_amount_yi': 0}):
            payload = FunnelParameters.load().snapshot
            payload['resolved'].update(changes)
            payload['effective_parameter_hash'] = parameter_hash(payload['resolved'], payload['rules'])
            with self.subTest(changes=changes), self.assertRaises(InputUnavailable):
                FunnelParameters.from_mapping(payload)


if __name__ == '__main__':
    unittest.main()
