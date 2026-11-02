"""Formula parity tests using controlled numerical vectors, never business claims."""
import ast
import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
import numpy as np
import pandas as pd
from .support import PARAMETERS, ROOT, INDICATORS, SCORING, FunnelScanner, context, market, stock
RuleCore = SCORING.RuleCore
fundamental_score = SCORING.fundamental_score
market_risk = SCORING.market_risk
sector_score = SCORING.sector_score
profile_from_bars = SCORING.profile_from_bars
technical_score = SCORING.technical_score
indicators = INDICATORS
SOURCE = ROOT.parent / 'thousand-stock-strategies/backend/src'

class ScoringTests(unittest.TestCase):

    def test_fundamental_thresholds_and_zero_values(self):
        facts = stock().fundamental
        self.assertEqual(fundamental_score(facts, 5)[0], 96)
        zeros = replace(facts, revenue_growth_pct=0, profit_growth_pct=0, roe_pct=0, debt_ratio_pct=0, northbound_ratio_pct=0)
        self.assertEqual(fundamental_score(zeros, 1)[0], 55)
        bad = replace(zeros, revenue_growth_pct=-11, profit_growth_pct=-21, roe_pct=-1, debt_ratio_pct=81, northbound_ratio_pct=-0.31)
        self.assertEqual(fundamental_score(bad, 0.29)[0], 0)

    def test_sector_blend_and_explicit_unit(self):
        facts = replace(stock().sector_input, stock_flow_score=60, board_flow_score=90)
        self.assertEqual(sector_score(facts)[0], 81)

    def test_market_risk_uses_more_severe_observed_dimension(self):
        self.assertEqual(market_risk(market(fear_greed_index=20), PARAMETERS)[:2], ('danger', 25.0))
        self.assertEqual(market_risk(market(fear_greed_index=40), PARAMETERS)[:2], ('warning', 12.0))
        self.assertEqual(market_risk(market(fear_greed_index=85, index_close=3300, index_ma20=3500), PARAMETERS)[:2], ('danger', 20.0))

    def test_rescue_cannot_override_hard_buy_gate(self):
        rules = RuleCore(PARAMETERS)
        args = dict(total_score=100, effective_buy_score=52, effective_watch_score=45, hard_buy_gate_ok=False, hard_watch_gate_ok=False, buy_rescue_ready=True, watch_rescue_ready=True, sector_buy_blocked=True, special_sell=False)
        self.assertEqual(rules._decide_signal(**args)[0], 'skip')
        self.assertEqual(rules._decide_signal(**dict(args, hard_watch_gate_ok=True))[0], 'watch')

    def test_identical_paths_are_downgraded_by_correlation(self):
        result = FunnelScanner(PARAMETERS, indicators=INDICATORS).run(context(), market(), [stock(), stock('SZ:000001')])
        self.assertEqual(result.status, 'completed')
        self.assertEqual(sum((c.signal == 'buy' for c in result.candidates)), 1)
        self.assertTrue(any((any(('correlation_downgraded' in r for r in c.reasons)) for c in result.candidates)))

    def test_raw_limit_prevents_research_buy(self):
        item = stock()
        item = replace(item, raw_high_limit=item.raw_close)
        candidate = FunnelScanner(PARAMETERS, indicators=INDICATORS).run(context(), market(), [item]).candidates[0]
        self.assertNotEqual(candidate.signal, 'buy')

    @unittest.skipUnless(SOURCE.is_dir(), 'source checkout not present; source parity not verified')
    def test_dual_track_technical_score_matches_source_with_identical_profile(self):
        path = SOURCE / 'domain/selection/funnel.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'TechnicalScanner'))
        node = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'score_technical'))

        class RemoveApplicationImports(ast.NodeTransformer):

            def visit_ImportFrom(self, node):
                return None
        node = RemoveApplicationImports().visit(node)
        namespace = {name: getattr(indicators, name) for name in dir(indicators) if name.startswith('calculate_')}
        namespace.update(pd=pd, np=np, MIN_TECHNICAL_BAR_COUNT=30, logger=logging.getLogger('source_formula_oracle'))
        exec(compile('from __future__ import annotations\n' + ast.unparse(node), str(path), 'exec'), namespace)
        frame = stock().qfq_bars.set_index('date')
        profile = profile_from_bars(frame, INDICATORS)
        owner = SimpleNamespace(_get_stock_profile_lean=lambda *args: profile)
        expected = namespace['score_technical'](owner, frame, '600000', 'fixture')
        actual = technical_score(frame, profile, INDICATORS)
        self.assertEqual(actual, expected)

    @unittest.skipUnless(SOURCE.is_dir(), 'source checkout not present; source parity not verified')
    def test_source_decision_formula_matches_in_boundary_matrix(self):
        path = SOURCE / 'domain/selection/funnel.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'FunnelSelector'))
        node = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_decide_signal'))
        namespace = dict(FunnelSignal=SimpleNamespace(BUY=SimpleNamespace(value='buy'), WATCH=SimpleNamespace(value='watch'), SKIP=SimpleNamespace(value='skip')))
        exec(compile('from __future__ import annotations\n' + ast.unparse(node), str(path), 'exec'), namespace)
        rules = RuleCore(PARAMETERS)
        for total in (0, 40, 44.99, 45, 48, 51.99, 52, 100):
            for buy in (False, True):
                for watch in (False, True):
                    for rescue in (False, True):
                        args = dict(total_score=total, effective_buy_score=52, effective_watch_score=45, hard_buy_gate_ok=buy, hard_watch_gate_ok=watch, buy_rescue_ready=rescue, watch_rescue_ready=rescue, sector_buy_blocked=False, special_sell=False)
                        self.assertEqual(rules._decide_signal(**args), namespace['_decide_signal'](rules, **args))
if __name__ == '__main__':
    unittest.main()
