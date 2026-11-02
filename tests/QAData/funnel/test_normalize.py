"""Constructed storage documents exercise units/hash guards, not real coverage."""
from copy import deepcopy
from datetime import datetime, time
import unittest

from run._funnel_packages import component
from tests.QAStrategy.funnel.support import PACKAGES, DAY, TZ, stock, evidence

DATA = component(PACKAGES, 'QAData', 'normalize')


def documents():
    frame = stock().qfq_bars
    raw = []
    adjusted = []
    bars = []
    units = dict(price='CNY', vol='100-share lots', amount='CNY')
    for row in frame.to_dict('records'):
        bars.append(dict(open=row['open'], high=row['high'], low=row['low'], close=row['close'],
                         vol=row['volume'] / 100, amount=row['amount'], code='600000', market='SH',
                         security_id=row['security_id'], date=str(row['date']),
                         date_stamp=datetime.combine(row['date'], time(), TZ).timestamp()))
    version = DATA.digest(bars)
    for bar in bars:
        raw.append(dict(bar, adjustment='raw', content_hash=DATA.digest(bar), units=units,
                        fetched_at=evidence().available_at.isoformat(), source='contract_fixture'))
        qfq = dict(bar, adj=1.0, snapshot_id='fixture_snapshot', adjustment='qfq', anchor=str(DAY),
                   algorithm='fixture_identity', raw_version=version, actions_version='fixture_actions', units=units)
        adjusted.append(dict(qfq, content_hash=DATA.digest(qfq), source='contract_fixture',
                             fetched_at=evidence().available_at.isoformat()))
    return adjusted, raw


class NormalizeTests(unittest.TestCase):
    def normalize(self, adjusted, raw):
        return DATA.canonical_qfq_window(adjusted, raw, security_id='SH:600000',
                                         snapshot_id='fixture_snapshot', anchor=DAY)

    def test_exact_hashes_and_declared_unit_conversion(self):
        qfq, raw = documents()
        window = self.normalize(qfq, raw)
        self.assertEqual(window.frame.volume.iloc[-1], raw[-1]['vol'] * 100)
        self.assertEqual(window.frame.amount.iloc[-1], raw[-1]['amount'])
        self.assertEqual(window.metadata['raw_version'], qfq[-1]['raw_version'])
        self.assertEqual(window.metadata['calendar_coverage'], 'not_verified_by_normalizer')

    def test_missing_units_hash_identity_and_anchor_rejected(self):
        for change in ({'units': {}}, {'raw_version': 'wrong'}, {'snapshot_id': 'wrong'},
                       {'anchor': '2026-10-29'}, {'content_hash': 'wrong'}, {'security_id': 'SZ:000001'}):
            qfq, raw = documents()
            qfq[-1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.normalize(qfq, raw)

    def test_partial_reordered_or_mutated_raw_window_rejected(self):
        qfq, raw = documents()
        bad = deepcopy(raw)
        bad[-1]['close'] += 0.01
        for rows in (raw[:-1], raw[::-1], bad):
            with self.assertRaises(ValueError):
                self.normalize(qfq, rows)
