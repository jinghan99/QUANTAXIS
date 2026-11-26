"""Tencent benchmark source tests; no network access."""
import unittest

from run._funnel_packages import component, load_funnel_packages

BENCH = component(load_funnel_packages(('QAFetch',)), 'QAFetch', 'benchmark')


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


def payload(rows):
    return {'code': 0, 'msg': '', 'data': {'sh000001': {'day': rows}}}


class BenchmarkSourceTests(unittest.TestCase):
    def test_parses_ohlc_and_ends_at_requested_date(self):
        rows = [
            ['2026-11-02', '3614.31', '3638.03', '3648.13', '3594.77', '565372836'],
            ['2026-11-03', '3624.58', '3608.10', '3624.58', '3580.38', '536848407'],
        ]
        session = FakeSession(payload(rows))
        bars = BENCH.TencentBenchmarkSource(session=session).fetch(
            'tencent:sh_comp', start='2026-11-01', end='2026-11-03')
        self.assertEqual([bar.bar_time for bar in bars], ['2026-11-02', '2026-11-03'])
        self.assertAlmostEqual(bars[-1].close, 3608.10)
        self.assertAlmostEqual(bars[-1].high, 3624.58)
        self.assertAlmostEqual(bars[-1].low, 3580.38)
        self.assertEqual(bars[-1].benchmark_id, 'tencent:sh_comp')
        self.assertIn('qfq', session.calls[0][1]['params']['param'])

    def test_end_date_mismatch_is_rejected(self):
        session = FakeSession(payload([
            ['2026-11-02', '3614.31', '3638.03', '3648.13', '3594.77', '1']]))
        with self.assertRaises(BENCH.BenchmarkSourceError):
            BENCH.TencentBenchmarkSource(session=session).fetch(
                'tencent:sh_comp', start='2026-11-01', end='2026-11-03')

    def test_invalid_ohlc_is_rejected(self):
        session = FakeSession(payload([
            ['2026-11-03', '3624.58', '3608.10', '3500.00', '3580.38', '1']]))
        with self.assertRaises(BENCH.BenchmarkSourceError):
            BENCH.TencentBenchmarkSource(session=session).fetch(
                'tencent:sh_comp', start='2026-11-03', end='2026-11-03')

    def test_unsupported_benchmark_is_rejected(self):
        with self.assertRaises(BENCH.BenchmarkSourceError):
            BENCH.TencentBenchmarkSource().fetch(
                'unknown:index', start='2026-11-01', end='2026-11-03')


if __name__ == '__main__':
    unittest.main()
