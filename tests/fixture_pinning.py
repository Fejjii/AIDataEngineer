"""Test-only helper: re-pin a mutated copy of the Vantara tiny fixtures.

Regression tests that mutate a tmp copy of the tiny fixtures must re-hash the copy and
point every pinned-digest constant at it, or the F-M5 integrity check rejects the copy
before the gate under test runs. Never import this from ``src`` or ``synthetic``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import synthetic.vantara.integrity as integrity

import aide.app.supervisor as supervisor
import aide.connectors.snowflake.live_probe as live_probe
import aide.connectors.snowflake.manifest as manifest

# Every module that holds its own copy of the pinned digest (``from ... import``).
_PIN_HOLDERS = (integrity, manifest, supervisor, live_probe)


def repin_fixture_tree(tiny_root: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Rewrite the copied manifest's CSV hashes and pin its new digest for this test.

    Returns the new manifest SHA-256. The constants are restored when ``monkeypatch``
    is undone; the committed manifest and the committed pin are never touched.
    """
    manifest_path = tiny_root / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for version, hashes in payload["file_hashes"]["csv"].items():
        for relative in hashes:
            path = tiny_root / version / "csv" / relative
            if path.is_file():
                hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    for module in _PIN_HOLDERS:
        monkeypatch.setattr(module, "PINNED_TINY_MANIFEST_SHA256", digest)
    return digest
