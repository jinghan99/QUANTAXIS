"""Dragon repository tests with an in-memory fake database (no pymongo needed)."""
import copy
import unittest

from pymongo.errors import OperationFailure

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QASU.dragon.repository import DragonRepository


class DuplicateKey(Exception):
    code = 11000


def _match(row, query):
    for field, expected in query.items():
        if isinstance(expected, dict):
            if "$ne" in expected and row.get(field) == expected["$ne"]:
                return False
        elif row.get(field) != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction=None):
        if isinstance(key, list):
            for field, order in reversed(key):
                self.rows.sort(key=lambda row: row.get(field) or "", reverse=order < 0)
        else:
            self.rows.sort(key=lambda row: row.get(key) or "", reverse=direction == -1)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def __iter__(self):
        return iter(self.rows)


class FakeCollection:
    def __init__(self, unique=None):
        self.rows = []
        self.unique = unique
        self.dropped_legacy = False

    def create_index(self, *args, **kwargs):
        return None

    def drop_index(self, name):
        if name == 'environment_1_run_id_1_security_id_1' and not self.dropped_legacy:
            self.dropped_legacy = True
            raise OperationFailure('index not found with name [%s]' % name, code=27)
        return None

    def insert_one(self, document):
        if self.unique and any(
                all(row.get(key) == document.get(key) for key in self.unique)
                for row in self.rows):
            raise DuplicateKey()
        self.rows.append(copy.deepcopy(document))

    def insert_many(self, documents, ordered=False):
        for document in documents:
            self.rows.append(copy.deepcopy(document))

    def find(self, query, projection=None, **kwargs):
        return FakeCursor([row for row in self.rows if _match(row, query)])

    def find_one(self, query, projection=None, **kwargs):
        return next((copy.deepcopy(row) for row in self.rows if _match(row, query)), None)

    def update_one(self, query, update, upsert=False, max_time_ms=None, **kwargs):
        # 与 pymongo 保持一致：写操作不接受 max_time_ms，传入即 TypeError。
        if max_time_ms is not None:
            raise TypeError("Collection.update_one() got an unexpected keyword argument 'max_time_ms'")
        for row in self.rows:
            if _match(row, query):
                row.update(copy.deepcopy(update.get("$set", {})))
                return
        if upsert:
            row = {**query, **copy.deepcopy(update.get("$set", {}))}
            self.rows.append(row)


class FakeDB(dict):
    def __getitem__(self, name):
        if name not in self:
            unique = ("environment", "run_id") if name == "dragon_scan_runs" else None
            dict.__setitem__(self, name, FakeCollection(unique))
        return dict.__getitem__(self, name)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.repo = DragonRepository(self.db, environment="dev")
        self.repo.initialize()

    def test_run_lifecycle_and_idempotent_create(self):
        task = {"run_id": "r1", "status": "queued", "phase": "queued"}
        first, created = self.repo.create_run(task)
        self.assertTrue(created)
        second, created_again = self.repo.create_run(task)
        self.assertFalse(created_again)
        self.assertEqual(second["run_id"], "r1")
        self.repo.update_run("r1", {"status": "completed"})
        self.assertEqual(self.repo.get_run("r1")["status"], "completed")
        self.assertEqual([row["run_id"] for row in self.repo.list_runs()], ["r1"])

    def test_candidates_are_upserted_and_sorted(self):
        self.repo.create_run({"run_id": "r2", "status": "queued"})
        self.repo.save_candidates("r2", [
            {"security_id": "SH:600000", "rank": 2, "score": 0.5},
            {"security_id": "SH:600001", "rank": 1, "score": 0.9},
        ])
        self.repo.save_candidates("r2", [
            {"security_id": "SH:600000", "rank": 1, "score": 0.95},
        ])
        rows = self.repo.candidates("r2")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["security_id"], "SH:600000")
        self.assertEqual(rows[0]["score"], 0.95)

    def test_events_and_environment_isolation(self):
        self.repo.create_run({"run_id": "r3", "status": "queued"})
        self.repo.save_events("r3", [
            {"event_id": "e1", "event_date": "2026-01-05", "security_id": "SH:600000"},
        ])
        self.assertEqual(len(self.repo.events("r3")), 1)
        other = DragonRepository(self.db, environment="prod")
        self.assertIsNone(other.get_run("r3"))
        self.assertEqual(other.candidates("r3"), [])

    def test_same_security_in_two_boards_is_preserved(self):
        self.repo.create_run({"run_id": "r4", "status": "queued"})
        self.repo.save_candidates("r4", [
            {"security_id": "SH:600000", "board_id": "b1", "rank": 1, "score": 0.9},
            {"security_id": "SH:600000", "board_id": "b2", "rank": 2, "score": 0.8},
        ])
        rows = self.repo.candidates("r4")
        self.assertEqual({row["board_id"] for row in rows}, {"b1", "b2"})
        self.assertEqual(len(rows), 2)


if __name__ == "__main__":
    unittest.main()


class LegacyIndexDropTests(unittest.TestCase):
    def test_unexpected_drop_index_error_is_not_swallowed(self):
        from pymongo.errors import OperationFailure as Failure

        class BrokenCollection(FakeCollection):
            def drop_index(self, name):
                raise Failure('not authorized', code=13)

        class BrokenDB(dict):
            def __getitem__(self, name):
                if name not in self:
                    dict.__setitem__(self, name, BrokenCollection())
                return dict.__getitem__(self, name)

        repo = DragonRepository(BrokenDB(), environment='dev')
        with self.assertRaises(Failure):
            repo.initialize()


class WriteTimeoutKwargTests(unittest.TestCase):
    """写操作不能传 max_time_ms：之前它让 update_run 抛 TypeError，运行永远停留在 queued。"""

    def test_update_run_does_not_pass_query_only_kwarg(self):
        from tests.QASU.dragon.test_repository import FakeDB as RepoFakeDB

        repo = DragonRepository(RepoFakeDB(), environment='dev')
        repo.initialize()
        run, created = repo.create_run({'run_id': 'r1', 'status': 'queued', 'phase': 'queued'})
        self.assertTrue(created)
        repo.update_run('r1', {'status': 'running', 'phase': 'scan'})
        self.assertEqual(repo.get_run('r1')['status'], 'running')

    def test_save_events_does_not_pass_query_only_kwarg(self):
        repo = DragonRepository(FakeDB(), environment='dev')
        repo.initialize()
        saved = repo.save_events('r1', [{'event_id': 'e1', 'security_id': 'SH:600000',
                                         'event_date': '2026-12-10', 'event_type': 'limit_up'}])
        self.assertEqual(saved, 1)
