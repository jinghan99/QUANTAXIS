"""Strategy adapter registry: one backend, explicit per-strategy failures."""
import types
import unittest
from unittest.mock import patch

from run._bootstrap import configure_backend

configure_backend('dev')

from QUANTAXIS.QAWebServer import strategies  # noqa: E402


class StrategyRegistryTests(unittest.TestCase):
    def test_mounts_every_strategy_and_isolates_failures(self):
        mounted = []

        def fake_import(name):
            if name.endswith('.funnel'):
                raise RuntimeError('model artifact missing')
            module = types.SimpleNamespace(
                mount=lambda database, **options: {
                    'routes': [(r'/fake/vpa', object)], 'close': lambda: mounted.append('closed')})
            return module

        with patch.object(strategies.importlib, 'import_module', side_effect=fake_import):
            routes, closers, statuses = strategies.mount_strategies(object())

        self.assertEqual(len(routes), 4)
        self.assertEqual([(item['id'], item['mounted']) for item in statuses],
                         [('funnel', False), ('vpa', True), ('chanvpa', True),
                          ('dragon', True), ('agent', True)])
        self.assertIn('model artifact missing', statuses[0]['error'])
        self.assertEqual([item[0] for item in closers], ['vpa', 'chanvpa', 'dragon', 'agent'])
        for _, close in closers:
            close()
        self.assertEqual(mounted, ['closed', 'closed', 'closed', 'closed'])

    def test_routes_are_plain_tornado_tuples(self):
        with patch.object(strategies.importlib, 'import_module',
                          side_effect=lambda name: types.SimpleNamespace(
                              mount=lambda database, **options: {'routes': [], 'close': lambda: None})):
            routes, closers, statuses = strategies.mount_strategies(object())
        self.assertEqual(routes, [])
        self.assertTrue(all(item['mounted'] for item in statuses))


if __name__ == '__main__':
    unittest.main()
