"""Read a frozen model artifact and report readiness; no feature calculation or scoring."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path
from threading import Lock
from typing import Any

MANIFEST_PATH = Path(__file__).with_name('models') / 'manifest.json'


class ModelSourceUnavailable(ValueError):
    pass


def verify_runtime(expected_version: str) -> str:
    """Accept one official CPU/full distribution, with the frozen version."""
    installed = {}
    for name in ('xgboost', 'xgboost-cpu'):
        try:
            installed[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    if len(installed) != 1:
        raise ModelSourceUnavailable('Exactly one official XGBoost distribution is required')
    name, version = next(iter(installed.items()))
    if version != expected_version:
        raise ModelSourceUnavailable('XGBoost runtime differs from verified source runtime')
    return name


class ModelArtifactSource:
    def __init__(self, manifest_path: str | Path = MANIFEST_PATH):
        self.path = Path(manifest_path)
        self._metadata = None
        self._booster = None
        self._lock = Lock()

    def _read_metadata(self) -> dict[str, Any]:
        if self._metadata is None:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data['schema_version'] != 1 or data['mode'] != 'research':
                raise ModelSourceUnavailable('unsupported model manifest schema/mode')
            names = data['feature_names']
            if not names or len(names) != len(set(names)) or data['feature_shift_bars'] != 1:
                raise ModelSourceUnavailable('invalid trained feature names/order/shift')
            digest = sha256(json.dumps(names, ensure_ascii=False, sort_keys=True,
                                       separators=(',', ':')).encode('utf-8')).hexdigest()
            if digest != data['feature_schema_hash']:
                raise ModelSourceUnavailable('model feature schema checksum mismatch')
            artifact = self.path.parent / data['artifact_file']
            raw = artifact.read_bytes()
            if sha256(raw).hexdigest() != data['artifact_sha256']:
                raise ModelSourceUnavailable('model artifact checksum mismatch')
            learner = json.loads(raw.decode('utf-8'))['learner']
            if int(learner['learner_model_param']['num_feature']) != len(names):
                raise ModelSourceUnavailable('model feature count mismatch')
            embedded = learner.get('feature_names', [])
            if embedded and embedded != names:
                raise ModelSourceUnavailable('model embedded feature names mismatch')
            if learner['objective']['name'] != 'binary:logistic':
                raise ModelSourceUnavailable('model objective differs from frozen binary:logistic')
            date.fromisoformat(data['training_end_date_upper_bound'])
            date.fromisoformat(data['availability_date'])
            self._metadata = data
        return self._metadata

    @property
    def manifest(self) -> dict[str, Any]:
        return deepcopy(self._read_metadata())

    def reload(self) -> dict[str, Any]:
        """Discard cached metadata/booster and re-validate the same manifest path."""
        with self._lock:
            self._metadata = None
            self._booster = None
        return self.describe()

    def load(self):
        with self._lock:
            if self._booster is None:
                metadata = self._read_metadata()
                verify_runtime(metadata['runtime_version'])
                import xgboost as xgb
                if xgb.__version__ != metadata['runtime_version']:
                    raise ModelSourceUnavailable('Imported XGBoost differs from its distribution metadata')
                booster = xgb.Booster(params={'nthread': 1, 'device': 'cpu'})
                booster.load_model(self.path.parent / metadata['artifact_file'])
                if booster.num_features() != len(metadata['feature_names']):
                    raise ModelSourceUnavailable('loaded model feature count mismatch')
                self._booster = booster
        return self._booster

    def describe(self) -> dict[str, Any]:
        try:
            self.load()
            metadata = self.manifest
            return {
                'component': 'xgb_model_runtime', 'status': 'available',
                'scope': 'research inference component only',
                'model_version': metadata['model_version'], 'artifact_sha256': metadata['artifact_sha256'],
                'runtime_version': metadata['runtime_version'], 'feature_names': metadata['feature_names'],
                'feature_shift_bars': metadata['feature_shift_bars'],
                'availability_date': metadata['availability_date'],
                'label_horizon_trading_days': metadata['label_policy']['horizon'],
                'reason': 'Model artifact/runtime verified; full input readiness remains separate.',
            }
        except (OSError, ValueError, KeyError, ImportError, importlib.metadata.PackageNotFoundError) as exc:
            return {'component': 'xgb_model_runtime', 'status': 'unavailable',
                    'reason': str(exc), 'error_type': type(exc).__name__}
