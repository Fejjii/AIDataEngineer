"""F-M5 follow-up: the test-only ``repin_fixture_tree`` helper for mutated fixture copies."""

from __future__ import annotations

import shutil
from pathlib import Path
from types import ModuleType
from uuid import UUID

import duckdb
import pytest
import synthetic.vantara.integrity as integrity
from tests.fixture_pinning import repin_fixture_tree

import aide.app.supervisor as supervisor
import aide.connectors.snowflake.live_probe as live_probe
import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.connectors.snowflake.manifest import (
    FixtureIntegrityError,
    load_csvs_into_dev,
    tiny_manifest_digest,
    verify_pinned_manifest,
)
from aide.profiling.fixtures import install_vantara_tables

TINY = Path("synthetic/vantara/fixtures/tiny")
WORKFLOW = UUID("12345678-1234-5678-1234-567812345678")
INVOICES = ("VANTARA_RAW", "BILLING", "INVOICES")
COMMITTED_PIN = integrity.PINNED_TINY_MANIFEST_SHA256


def _mutated_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    package = tmp_path / "pkg"
    tiny = package / "fixtures" / "tiny"
    shutil.copytree(TINY, tiny)
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    invoices = tiny / "v1" / "csv" / "billing" / "invoices.csv"
    lines = invoices.read_text(encoding="utf-8").splitlines(keepends=True)
    invoices.write_text("".join([*lines, lines[1]]), encoding="utf-8")
    return tiny


def _pin(module: ModuleType) -> str:
    return str(getattr(module, "PINNED_TINY_MANIFEST_SHA256"))  # noqa: B009


def _load_invoices() -> None:
    load_csvs_into_dev(
        duckdb.connect(),
        workflow_id=WORKFLOW,
        version="v1",
        selected=(INVOICES,),
        flattened=False,
    )


def test_mutated_copy_is_rejected_without_repin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mutated_copy(tmp_path, monkeypatch)
    with pytest.raises(FixtureIntegrityError):
        _load_invoices()


def test_repin_makes_a_mutated_copy_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tiny = _mutated_copy(tmp_path, monkeypatch)
    digest = repin_fixture_tree(tiny, monkeypatch)

    assert digest == tiny_manifest_digest() != COMMITTED_PIN
    _load_invoices()
    install_vantara_tables(duckdb.connect(), "v1")


def test_repin_updates_every_copied_pinned_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tiny = _mutated_copy(tmp_path, monkeypatch)
    digest = repin_fixture_tree(tiny, monkeypatch)

    # supervisor.py passes its imported copy to load_manifest_sources, which then
    # calls verify_pinned_manifest with it.
    assert _pin(supervisor) == digest
    assert verify_pinned_manifest(_pin(supervisor)) == digest
    assert _pin(manifest) == digest
    assert _pin(live_probe) == digest
    assert _pin(integrity) == digest


def test_repin_is_undone_with_the_monkeypatch(tmp_path: Path) -> None:
    with pytest.MonkeyPatch.context() as patch:
        tiny = _mutated_copy(tmp_path, patch)
        repin_fixture_tree(tiny, patch)
    for module in (integrity, manifest, supervisor, live_probe):
        assert _pin(module) == COMMITTED_PIN
    assert tiny_manifest_digest() == COMMITTED_PIN


def test_repin_stays_test_only() -> None:
    for root in (Path("src"), Path("synthetic")):
        for path in root.rglob("*.py"):
            assert "repin_fixture_tree" not in path.read_text(encoding="utf-8"), path
