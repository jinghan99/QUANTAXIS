"""Dragon parameters: defaults, JSON override and hash stability."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters


class ParameterTests(unittest.TestCase):
    def test_default_json_loads(self):
        params = DragonParameters.load()
        self.assertEqual(params.version, "dragon_v1")
        self.assertEqual(params.horizons, (1, 3, 5, 10, 20))
        self.assertTrue(params.exclude_bj)
        self.assertTrue(params.exclude_st)

    def test_override_and_hash_change(self):
        base = DragonParameters()
        changed = base.replace(board_limit=3)
        self.assertNotEqual(base.params_hash(), changed.params_hash())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "params.json"
            path.write_text(json.dumps({"version": "dragon_test", "board_limit": 2}),
                            encoding="utf-8")
            loaded = DragonParameters.load(path)
        self.assertEqual(loaded.version, "dragon_test")
        self.assertEqual(loaded.board_limit, 2)

    def test_unknown_field_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "params.json"
            path.write_text(json.dumps({"unknown": 1}), encoding="utf-8")
            with self.assertRaises(ValueError):
                DragonParameters.load(path)


if __name__ == "__main__":
    unittest.main()
