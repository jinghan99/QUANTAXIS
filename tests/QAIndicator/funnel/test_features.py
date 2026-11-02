"""Source formula parity in the indicator/feature responsibility layer."""
import ast
import unittest
import numpy as np
import pandas as pd
from tests.QAStrategy.funnel.support import ROOT, FEATURES, INDICATORS, stock
indicators = INDICATORS
SOURCE = ROOT.parent / 'thousand-stock-strategies/backend/src'

class IndicatorTests(unittest.TestCase):

    @unittest.skipUnless(SOURCE.is_dir(), 'source checkout absent; source feature parity not verified')
    def test_five_features_match_source_factor_chain(self):
        path = SOURCE / 'shared/xgboost/factor_pool.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        function = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'compute_all_factors'))
        selected = []
        for node in function.body:
            if isinstance(node, ast.Assign):
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id in {'close', 'high', 'low', 'volume', 'vol5', 'vol20'}:
                    selected.append(node)
                elif isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) and (target.slice.value in FEATURES.FEATURE_NAMES):
                    selected.append(node)
            elif isinstance(node, ast.Try) and "df['adx']" in ast.unparse(node):
                selected.extend(node.body)
        namespace = dict(np=np, pd=pd, df=stock().qfq_bars.copy())
        namespace.update({name: getattr(INDICATORS, name) for name in dir(INDICATORS) if name.startswith('calculate_')})
        exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])), str(path), 'exec'), namespace)
        expected = namespace['df'][list(FEATURES.FEATURE_NAMES)].shift(1)
        actual = FEATURES.feature_frame(stock().qfq_bars)[list(FEATURES.FEATURE_NAMES)]
        pd.testing.assert_frame_equal(actual, expected)

    @unittest.skipUnless(SOURCE.is_dir(), 'source checkout not present; source parity not verified')
    def test_indicator_formulas_match_source_on_identical_vectors(self):
        path = SOURCE / 'shared/indicators/library.py'
        names = {'calculate_rsi', 'calculate_macd', 'calculate_adx', 'calculate_atr', 'calculate_kdj', 'calculate_bollinger', 'calculate_cci', 'calculate_obv'}
        nodes = [n for n in ast.parse(path.read_text(encoding='utf-8')).body if isinstance(n, ast.FunctionDef) and n.name in names]
        namespace = dict(pd=pd, np=np)
        module = ast.Module(body=nodes, type_ignores=[])
        exec(compile('from __future__ import annotations\n' + ast.unparse(module), str(path), 'exec'), namespace)
        frame = stock().qfq_bars
        for name in names:
            if name in {'calculate_rsi', 'calculate_macd', 'calculate_bollinger'}:
                args = (frame.close,)
            elif name == 'calculate_obv':
                args = (frame.close, frame.volume)
            else:
                args = (frame.high, frame.low, frame.close)
            with self.subTest(name=name):
                a, b = (getattr(indicators, name)(*args), namespace[name](*args))
                if isinstance(a, pd.DataFrame):
                    pd.testing.assert_frame_equal(a, b)
                else:
                    pd.testing.assert_series_equal(a, b)
