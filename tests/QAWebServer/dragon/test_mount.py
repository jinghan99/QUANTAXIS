"""Dragon adapter mount test with a fake database (no MongoDB)."""
import unittest

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAWebServer.strategies.dragon import mount


class FakeCollection:
    def __init__(self):
        self.rows = []

    def drop_index(self, name):
        from pymongo.errors import OperationFailure
        raise OperationFailure('index not found', code=27)

    def create_index(self, *args, **kwargs):
        return None


class FakeDB(dict):
    def __getitem__(self, name):
        if name not in self:
            dict.__setitem__(self, name, FakeCollection())
        return dict.__getitem__(self, name)


class MountTests(unittest.TestCase):
    def test_mount_returns_routes_and_close(self):
        mounted = mount(FakeDB())
        self.assertTrue(mounted["routes"])
        self.assertTrue(any("/dragon/api/" in route[0] for route in mounted["routes"]))
        self.assertEqual(mounted["parameters"].version, "dragon_v2")
        mounted["close"]()


if __name__ == "__main__":
    unittest.main()
