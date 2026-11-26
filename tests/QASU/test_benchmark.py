"""Benchmark Mongo persistence tests using mongomock."""
import unittest

try:
    import mongomock
except ImportError:
    mongomock = None
if mongomock is not None:
    mongomock.SERVER_VERSION = '5.0.5'

from run._funnel_packages import component, load_funnel_packages

FETCH = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'benchmark')
REPO = component(load_funnel_packages(('QASU',)), 'QASU', 'benchmark').BenchmarkRepository


def bars():
    return [
        FETCH.BenchmarkBar(
            benchmark_id='tencent:sh_comp', bar_time='2026-11-02',
            open=3614.31, high=3648.13, low=3594.77, close=3638.03,
            volume=565372836.0, amount=None, source='tencent',
            observed_at='2026-11-03T08:00:00+00:00'),
        FETCH.BenchmarkBar(
            benchmark_id='tencent:sh_comp', bar_time='2026-11-03',
            open=3624.58, high=3624.58, low=3580.38, close=3608.10,
            volume=536848407.0, amount=None, source='tencent',
            observed_at='2026-11-03T08:00:00+00:00'),
    ]


@unittest.skipUnless(mongomock is not None, 'mongomock not installed')
class BenchmarkRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient()['quantaxis']
        self.repo = REPO(self.db)
        self.repo.initialize()

    def test_save_and_read_latest_window(self):
        receipt = self.repo.save(bars(), source='tencent',
                                 observed_at='2026-11-03T08:00:00+00:00')
        self.assertEqual(receipt['saved_count'], 2)
        readback = self.repo.bars('tencent:sh_comp', end_date='2026-11-03', limit=21)
        self.assertEqual([row['bar_time'] for row in readback],
                         ['2026-11-02', '2026-11-03'])
        self.assertAlmostEqual(readback[-1]['close'], 3608.10)
        self.assertEqual(self.repo.latest('tencent:sh_comp')['bar_time'], '2026-11-03')

    def test_save_is_idempotent(self):
        self.repo.save(bars(), source='tencent',
                       observed_at='2026-11-03T08:00:00+00:00', run_id='bm-1')
        self.repo.save(bars(), source='tencent',
                       observed_at='2026-11-03T09:00:00+00:00', run_id='bm-2')
        self.assertEqual(self.db.funnel_benchmark_klines.count_documents({}), 2)
        self.assertEqual(self.db.funnel_benchmark_runs.count_documents({}), 2)

    def test_empty_input_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save([], source='tencent',
                           observed_at='2026-11-03T08:00:00+00:00')


if __name__ == '__main__':
    unittest.main()
