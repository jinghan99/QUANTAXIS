"""Mongo-backed XGBoost model registry, activation audit and training runs."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

ACTIVE_KEY = 'dev:xgboost'
TRAINING_KEY = 'dev:xgboost:training'
DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / 'QAFetch/funnel/models/manifest.json'


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ModelRegistryError(RuntimeError):
    pass


class ModelRegistry:
    """Stores immutable model manifests and exactly one active version per environment."""

    def __init__(self, database: Any, *, default_manifest: str | Path = DEFAULT_MANIFEST):
        if database.name != 'quantaxis':
            raise ValueError('model registry requires the quantaxis database')
        self.db = database
        self.root = Path(__file__).resolve().parents[3]
        self.default_manifest = Path(default_manifest)
        self.versions = database['funnel_model_versions']
        self.training = database['funnel_training_runs']

    def _store_path(self, value: str | Path) -> str:
        path = Path(value)
        if not path.is_absolute():
            return path.as_posix()
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    def _resolve_path(self, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            return (self.root / path).resolve()
        if path.exists():
            return path
        text = path.as_posix()
        if text.startswith('/mnt/') and len(text) > 6 and text[6:7] == '/':
            candidate = Path(text[5].upper() + ':' + text[6:])
            if candidate.exists():
                return candidate
        return path

    def initialize(self) -> None:
        self.versions.create_index('active_key', unique=True,
                                   partialFilterExpression={'active_key': {'$exists': True}})
        self.versions.create_index([('created_at', DESCENDING)])
        self.versions.create_index([('status', ASCENDING), ('created_at', DESCENDING)])
        self.training.create_index('active_key', unique=True,
                                   partialFilterExpression={'active_key': {'$exists': True}})
        self.training.create_index([('started_at', DESCENDING)])
        self.training.create_index([('status', ASCENDING), ('started_at', DESCENDING)])

    # ------------------------------------------------------------- versions
    def ensure_default(self) -> dict[str, Any]:
        import json
        payload = json.loads(self.default_manifest.read_text(encoding='utf-8'))
        version = payload['model_version']
        existing = self.versions.find_one({'_id': version})
        if existing:
            return existing
        document = {
            '_id': version, 'model_version': version, 'schema_version': 1,
            'mode': 'research', 'environment': 'dev', 'algorithm_id': 'xgboost',
            'model_name': 'xgboost', 'status': 'ready', 'active': True, 'latest': True,
            'active_key': ACTIVE_KEY, 'source': 'bundled', 'manifest': payload,
            'manifest_path': self._store_path(self.default_manifest),
            'artifact_sha256': payload.get('artifact_sha256'),
            'metrics': {}, 'created_at': now(), 'updated_at': now(),
        }
        try:
            self.versions.insert_one(document)
        except DuplicateKeyError:
            # A concurrent starter may have created another active row first.
            self.set_active(version)
        return self.versions.find_one({'_id': version}) or document

    def set_active(self, version: str) -> dict[str, Any]:
        row = self.versions.find_one({'_id': version})
        if row is None:
            raise ModelRegistryError('model version not found: ' + version)
        if row.get('status') != 'ready':
            raise ModelRegistryError('model version is not ready: ' + version)
        self.versions.update_many(
            {'_id': {'$ne': version}, 'active_key': {'$exists': True}},
            {'$unset': {'active_key': ''}, '$set': {'active': False}})
        self.versions.update_one(
            {'_id': version},
            {'$set': {'active': True, 'latest': True, 'active_key': ACTIVE_KEY,
                      'updated_at': now()}})
        return self.versions.find_one({'_id': version})

    def activate(self, version: str, *, operator: str = 'web_ui', reason: str = '') -> dict[str, Any]:
        previous = self.active()
        row = self.set_active(version)
        self.db['funnel_model_activations'].insert_one({
            'model_version': version,
            'previous_model_version': previous.get('_id') if previous else None,
            'algorithm_id': 'xgboost', 'environment': 'dev',
            'operator': operator, 'reason': reason, 'created_at': now(),
        })
        return row

    def active(self) -> dict[str, Any] | None:
        return self.versions.find_one({'active_key': ACTIVE_KEY})

    def active_manifest_path(self) -> Path:
        row = self.active()
        if row:
            path = self._resolve_path(str(row.get('manifest_path') or ''))
            if path.is_file():
                return path
        return self.default_manifest

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        cursor = self.versions.find({}, {'manifest': 0}, max_time_ms=15000).sort(
            [('active', DESCENDING), ('created_at', DESCENDING)]).limit(max(1, min(limit, 100)))
        rows = []
        for row in cursor:
            row['_id'] = str(row['_id'])
            rows.append(row)
        return rows

    def get(self, version: str) -> dict[str, Any] | None:
        row = self.versions.find_one({'_id': version})
        if row:
            row['_id'] = str(row['_id'])
        return row

    def register(self, manifest: dict[str, Any], *, manifest_path: str | Path,
                 artifact_path: str | Path, metrics: dict[str, Any],
                 source: str = 'trained', activate: bool = False) -> dict[str, Any]:
        version = str(manifest['model_version'])
        document = {
            '_id': version, 'model_version': version, 'schema_version': 1,
            'mode': 'research', 'environment': 'dev', 'algorithm_id': 'xgboost',
            'model_name': 'xgboost', 'status': 'ready', 'active': False, 'latest': False,
            'source': source, 'manifest': manifest,
            'manifest_path': self._store_path(manifest_path),
            'artifact_path': self._store_path(artifact_path),
            'artifact_sha256': manifest.get('artifact_sha256'),
            'feature_names': manifest.get('feature_names'),
            'feature_schema_hash': manifest.get('feature_schema_hash'),
            'runtime_version': manifest.get('runtime_version'),
            'training_end_date_upper_bound': manifest.get('training_end_date_upper_bound'),
            'availability_date': manifest.get('availability_date'),
            'label_policy': manifest.get('label_policy'),
            'calibration': manifest.get('calibration'),
            'training_parameter_version_id': manifest.get('training_parameter_version_id'),
            'training_parameter_config_hash': manifest.get('training_parameter_config_hash'),
            'training_data_window': manifest.get('training_data_window'),
            'metrics': metrics, 'created_at': now(), 'updated_at': now(),
        }
        self.versions.replace_one({'_id': version}, document, upsert=True)
        if activate:
            self.set_active(version)
        return self.get(version) or document

    # ------------------------------------------------------------- training
    def start_training(self, training_run_id: str, config: dict[str, Any]) -> dict[str, Any]:
        document = {
            '_id': training_run_id, 'training_run_id': training_run_id,
            'status': 'queued', 'phase': 'queued', 'started_at': now(),
            'completed_at': None, 'config': config, 'metrics': {},
            'model_version': None, 'error': None,
            'active_key': TRAINING_KEY,
        }
        try:
            self.training.insert_one(document)
        except DuplicateKeyError as exc:
            raise ModelRegistryError('another XGBoost training is already active') from exc
        return self.training.find_one({'_id': training_run_id})

    def update_training(self, training_run_id: str, **fields: Any) -> None:
        fields['updated_at'] = now()
        self.training.update_one({'_id': training_run_id}, {'$set': fields})

    def finish_training(self, training_run_id: str, *, status: str, **fields: Any) -> None:
        fields.update(status=status, completed_at=now(), updated_at=now())
        self.training.update_one(
            {'_id': training_run_id},
            {'$set': fields, '$unset': {'active_key': ''}})

    def training_run(self, training_run_id: str) -> dict[str, Any] | None:
        row = self.training.find_one({'_id': training_run_id}, {'_id': 0})
        return row

    def training_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return list(self.training.find({}, {'_id': 0}, max_time_ms=15000)
                    .sort('started_at', DESCENDING).limit(max(1, min(limit, 100))))

    def active_training(self) -> dict[str, Any] | None:
        return self.training.find_one({'active_key': TRAINING_KEY}, {'_id': 0})
