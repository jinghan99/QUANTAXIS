"""Research schema guards; real Mongo write/readback is separately validated."""
from pathlib import Path
from copy import deepcopy
from datetime import date
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "QUANTAXIS/QAStrategy"))
from vpa.components import component
repo = component("QASU", "repository")
calendar = component("QAFetch", "calendar")


class IndexCollection:
    def __init__(self): self.indexes = []
    def create_index(self, keys, **options): self.indexes.append((keys, options))


class IndexDB:
    name = "quantaxis"
    def __init__(self):
        for name in ("vpa_research_runs", "vpa_research_events", "vpa_research_trades", "vpa_reference_snapshots"):
            setattr(self, name, IndexCollection())


class ReferenceCollection:
    """Model only the production upsert and readback contract, without Mongo I/O."""

    def __init__(self):
        self.documents = []
        self.readback = lambda document: document

    def update_one(self, query, update, *, upsert):
        if not upsert:
            raise AssertionError("reference upsert required")
        if not any(all(row.get(key) == value for key, value in query.items())
                   for row in self.documents):
            self.documents.append(deepcopy(update["$setOnInsert"]))

    def find_one(self, query, projection, *, max_time_ms):
        if max_time_ms != 15000:
            raise AssertionError("ordinary timeout changed")
        row = next((row for row in self.documents
                    if all(row.get(key) == value for key, value in query.items())), None)
        return self.readback(deepcopy(row))


class RepositoryTests(unittest.TestCase):
    def test_initialization_is_explicit_and_only_research_collections(self):
        database = IndexDB()
        repository = repo.ResearchRepository(database)
        self.assertFalse(database.vpa_research_runs.indexes)
        repository.initialize()
        active = next(options for keys, options in database.vpa_research_runs.indexes if keys == "active_key")
        self.assertTrue(active["unique"])
        self.assertEqual(active["partialFilterExpression"], {"active_key": {"$exists": True}})
        self.assertTrue(database.vpa_research_events.indexes[0][1]["unique"])

    def test_wrong_database_and_nonfinite_hash_rejected(self):
        class WrongDB: name = "QAREALTIME"
        with self.assertRaises(ValueError): repo.ResearchRepository(WrongDB())
        with self.assertRaises(ValueError): repo.content_hash({"value": float("nan")})

    def reference_repository(self):
        database = IndexDB()
        database.vpa_reference_snapshots = ReferenceCollection()
        return repo.ResearchRepository(database), database.vpa_reference_snapshots

    def calendar_payload(self):
        source = calendar.calendar_window("SH", date(2026, 1, 5), date(2026, 10, 30))["sources"][0]
        return dict(source, kind="calendar", environment="dev")

    def test_calendar_source_hash_is_preserved_and_upsert_is_idempotent(self):
        repository, collection = self.reference_repository()
        payload = self.calendar_payload()
        original = deepcopy(payload)
        first = repository.save_reference(payload)
        normalized = dict(payload)
        normalized["source_content_hash"] = normalized.pop("content_hash")
        self.assertEqual(first["content_hash"], repo.content_hash(normalized))
        self.assertTrue(first["readback_verified"])
        self.assertEqual(collection.documents[0]["source_content_hash"], payload["content_hash"])
        self.assertNotEqual(first["content_hash"], payload["content_hash"])
        captured = collection.documents[0]["captured_at"]
        self.assertEqual(repository.save_reference(payload), first)
        self.assertEqual(repository.save_reference(normalized), first)
        self.assertEqual(len(collection.documents), 1)
        self.assertEqual(collection.documents[0]["captured_at"], captured)
        self.assertEqual(payload, original)

    def test_execution_without_source_hash_retains_existing_hash_contract(self):
        repository, collection = self.reference_repository()
        payload = dict(kind="execution", environment="dev", security_id="SH:600000",
                       source="constructed_contract_fixture", daily_status=[])
        saved = repository.save_reference(payload)
        self.assertEqual(saved["content_hash"], repo.content_hash(payload))
        self.assertNotIn("source_content_hash", collection.documents[0])

    def test_missing_or_conflicting_readback_fails_closed(self):
        for change in (lambda row: None,
                       lambda row: dict(row, source_content_hash="altered"),
                       lambda row: dict(row, content_hash="altered")):
            with self.subTest(change=change):
                repository, collection = self.reference_repository()
                collection.readback = change
                with self.assertRaisesRegex(RuntimeError, "reference write/readback mismatch"):
                    repository.save_reference(self.calendar_payload())

    def test_conflicting_source_hashes_are_rejected_before_write(self):
        repository, collection = self.reference_repository()
        payload = dict(self.calendar_payload(), source_content_hash="conflicting")
        with self.assertRaisesRegex(ValueError, "conflicting source content hashes"):
            repository.save_reference(payload)
        self.assertFalse(collection.documents)


if __name__ == "__main__": unittest.main()
