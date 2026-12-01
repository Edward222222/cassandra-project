"""Save and load trained models, refusing any file that has been changed.

Model files are Python pickles (via joblib), and loading a pickle can run code, so
a tampered model file is a real attack route. Every saved model is recorded in a
manifest with its SHA-256 hash and the settings it was trained with; ``load``
recomputes the hash and refuses to unpickle anything that does not match.
Trained models are regenerable and never committed to git.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import joblib

from cassandra import config


class ModelIntegrityError(RuntimeError):
    """A model file is missing from the manifest or its contents have changed."""


def models_dir() -> Path:
    return config.processed_dir() / "models"


def _manifest_path() -> Path:
    return models_dir() / "manifest.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_manifest() -> dict:
    path = _manifest_path()
    return json.loads(path.read_text()) if path.exists() else {}


def save(model, name: str, info: dict | None = None) -> Path:
    """Write ``model`` as ``<name>.joblib`` and record its hash and settings."""
    models_dir().mkdir(parents=True, exist_ok=True)
    path = models_dir() / f"{name}.joblib"
    joblib.dump(model, path)
    manifest = _read_manifest()
    manifest[name] = {"file": path.name, "sha256": _sha256(path), **(info or {})}
    _manifest_path().write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return path


def info(name: str) -> dict:
    """Settings recorded for ``name`` when it was saved (no file is unpickled)."""
    entry = _read_manifest().get(name)
    if entry is None:
        raise ModelIntegrityError(f"model '{name}' is not in the manifest")
    return dict(entry)


def load(name: str):
    """Load a model only if its file matches the hash recorded when it was saved."""
    entry = _read_manifest().get(name)
    if entry is None:
        raise ModelIntegrityError(f"model '{name}' is not in the manifest")
    path = models_dir() / entry["file"]
    if not path.exists() or _sha256(path) != entry["sha256"]:
        raise ModelIntegrityError(
            f"model '{name}' does not match its recorded hash; refusing to load")
    # The file was verified against the manifest hash above before unpickling.
    return joblib.load(path)  # nosec B301
