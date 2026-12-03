"""Pinned integrity of the committed Vantara tiny fixtures.

The manifest digest is a committed constant, never derived from the file at
runtime. Every CSV is checked against the per-file SHA-256 recorded in a manifest
that itself matches the pin.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from aide.domain.failures import FailureClass

# SHA-256 of the committed synthetic/vantara/fixtures/tiny/manifest.json. Update it in
# the same commit whenever the tiny fixtures are regenerated.
PINNED_TINY_MANIFEST_SHA256 = "e1f11b93e907e968085d5fa54f07a519f931a35809d80ee1b4a5802cc9f564fc"


class FixtureIntegrityError(ValueError):
    """A pinned fixture file does not match the pinned manifest."""

    failure_class = FailureClass.SOURCE_DATA_INVALID

    def __init__(self, detail: str) -> None:
        super().__init__(f"{FailureClass.SOURCE_DATA_INVALID.value}: {detail}")


def pinned_csv_hashes(version: str, *, manifest_path: Path) -> dict[str, str]:
    raw = manifest_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINNED_TINY_MANIFEST_SHA256:
        raise FixtureIntegrityError("tiny manifest.json does not match the pinned digest")
    hashes = json.loads(raw).get("file_hashes", {}).get("csv", {}).get(version)
    if not isinstance(hashes, dict):
        raise FixtureIntegrityError(f"no pinned CSV hashes for fixture version {version}")
    return {str(key): str(value) for key, value in hashes.items()}


def verify_pinned_csv(path: Path, version: str, *, manifest_path: Path) -> None:
    """Raise :class:`FixtureIntegrityError` unless ``path`` matches its pinned SHA-256."""
    relative = f"{path.parent.name}/{path.name}"
    expected = pinned_csv_hashes(version, manifest_path=manifest_path).get(relative)
    if expected is None:
        raise FixtureIntegrityError(f"{version}/{relative} is not pinned in the manifest")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise FixtureIntegrityError(f"{version}/{relative} does not match its pinned SHA-256")


__all__ = [
    "PINNED_TINY_MANIFEST_SHA256",
    "FixtureIntegrityError",
    "pinned_csv_hashes",
    "verify_pinned_csv",
]
