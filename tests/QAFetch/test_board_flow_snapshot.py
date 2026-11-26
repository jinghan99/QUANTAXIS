"""Board fund-flow snapshot reader tests; mongomock only, no network."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

SNAPSHOT = component(load_funnel_packages(('QAFetch',)), 'QAFetch',
                     'board_flow_snapshot')


def row(**overrides):
    value = {
        'board_name': '半导体', 'board_type': 'industry', 'source': 'sina',
        'as_of_date': '2026-11-03', 'observed_at': '2026-11-03T07:30:00+00:00',
        'factor_version': 'board_flow_v1', 'source_quality': 'ok',
        'is_proxy': False, 'real_main_flow': 200_000_000.0,
        'real_main_flow_ratio': 11.11, 'board_flow_score': 55.0,
        'run_id': 'bf_fixture',
    }
    value.update(overrides)
    return value


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class BoardFlowSnapshotReaderTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.reader = SNAPSHOT.BoardFlowSnapshotReader(self.db, source='sina')

    def test_reads_real_flow_and_recomputes_score(self):
        self.db.board_flow_snapshots.insert_one(row())
        result = self.reader.latest('2026-11-03', ['半导体'])
        self.assertEqual(list(result), ['半导体'])
        item = result['半导体']
        self.assertAlmostEqual(item['real_main_flow'], 200_000_000.0)
        self.assertAlmostEqual(item['real_main_flow_yi'], 2.0)
        self.assertAlmostEqual(item['board_flow_score'], 55.0)
        self.assertEqual(item['source'], 'sina')
        self.assertEqual(item['factor_version'], 'board_flow_v1')

    def test_missing_date_is_explicitly_empty(self):
        self.assertEqual(self.reader.latest('2026-11-02'), {})

    def test_other_source_is_not_used(self):
        self.db.board_flow_snapshots.insert_one(row(source='eastmoney'))
        self.assertEqual(self.reader.latest('2026-11-03'), {})

    def test_duplicate_board_name_is_ambiguous(self):
        self.db.board_flow_snapshots.insert_one(row())
        self.db.board_flow_snapshots.insert_one(row(board_type='concept'))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_mixed_observation_times_are_rejected(self):
        self.db.board_flow_snapshots.insert_one(row())
        self.db.board_flow_snapshots.insert_one(
            row(board_name='银行', observed_at='2026-11-03T03:00:00+00:00'))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_mixed_runs_are_rejected(self):
        self.db.board_flow_snapshots.insert_one(row())
        self.db.board_flow_snapshots.insert_one(
            row(board_name='银行', run_id='bf_other'))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_latest_completed_run_is_selected(self):
        self.db.board_flow_runs.insert_one({
            '_id': 'bf_new', 'source': 'sina', 'as_of_date': '2026-11-03',
            'status': 'completed', 'created_at': '2026-11-03T08:00:00+00:00'})
        self.db.board_flow_snapshots.insert_one(row(run_id='bf_new'))
        self.db.board_flow_snapshots.insert_one(
            row(board_name='银行', run_id='bf_old'))
        result = self.reader.latest('2026-11-03')
        self.assertEqual(list(result), ['半导体'])
        self.assertEqual(result['半导体']['run_id'], 'bf_new')

    def test_proxy_flow_is_rejected(self):
        self.db.board_flow_snapshots.insert_one(row(is_proxy=True))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_score_mismatch_is_rejected(self):
        self.db.board_flow_snapshots.insert_one(row(board_flow_score=60.0))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_observed_date_must_match_as_of(self):
        self.db.board_flow_snapshots.insert_one(
            row(observed_at='2026-11-02T07:30:00+00:00'))
        with self.assertRaises(SNAPSHOT.BoardFlowSnapshotError):
            self.reader.latest('2026-11-03')

    def test_source_is_required(self):
        with self.assertRaises(ValueError):
            SNAPSHOT.BoardFlowSnapshotReader(self.db, source='')


class BoardFlowScoreTests(unittest.TestCase):
    def test_source_formula(self):
        self.assertEqual(SNAPSHOT.board_flow_score(0.0), 50.0)
        self.assertEqual(SNAPSHOT.board_flow_score(200_000_000.0), 55.0)
        self.assertEqual(SNAPSHOT.board_flow_score(-200_000_000.0), 45.0)
        self.assertEqual(SNAPSHOT.board_flow_score(100_000_000_000.0), 75.0)
        self.assertEqual(SNAPSHOT.board_flow_score(-100_000_000_000.0), 25.0)


if __name__ == '__main__':
    unittest.main()
