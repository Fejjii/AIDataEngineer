"""F-M5 regression: fixture pinning must detect tampered CSVs and manifests."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from uuid import UUID

import duckdb
import pytest

import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.connectors.snowflake.manifest import (
    PINNED_TINY_MANIFEST_SHA256,
    FixtureIntegrityError,
    load_csvs_into_dev,
    tiny_manifest_digest,
    verify_pinned_manifest,
)
from aide.domain.failures import FailureClass
from aide.profiling.fixtures import DEMO_SELECTED_ADDRESSES, install_vantara_tables

TINY = Path("synthetic/vantara/fixtures/tiny")
WORKFLOW = UUID("12345678-1234-5678-1234-567812345678")
INVOICES = ("VANTARA_RAW", "BILLING", "INVOICES")


def flip_one_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    index = len(data) // 2
    data[index] = ord("7") if data[index] != ord("7") else ord("8")
    path.write_bytes(bytes(data))


@pytest.fixture
def tampered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    package = tmp_path / "pkg"
    tiny = package / "fixtures" / "tiny"
    shutil.copytree(TINY, tiny)
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    return tiny


def test_committed_manifest_matches_the_pinned_constant() -> None:
    assert tiny_manifest_digest() == PINNED_TINY_MANIFEST_SHA256
    assert verify_pinned_manifest(PINNED_TINY_MANIFEST_SHA256) == PINNED_TINY_MANIFEST_SHA256


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_committed_fixtures_load(version: str) -> None:
    conn = duckdb.connect()
    install_vantara_tables(conn, version)
    loaded = load_csvs_into_dev(
        conn,
        workflow_id=WORKFLOW,
        version=version,
        selected=DEMO_SELECTED_ADDRESSES,
        flattened=False,
    )
    assert len(loaded) == len(DEMO_SELECTED_ADDRESSES)


def test_byte_flip_in_csv_fails_dev_load(tampered: Path) -> None:
    flip_one_byte(tampered / "v1" / "csv" / "billing" / "invoices.csv")
    with pytest.raises(FixtureIntegrityError) as caught:
        load_csvs_into_dev(
            duckdb.connect(),
            workflow_id=WORKFLOW,
            version="v1",
            selected=(INVOICES,),
            flattened=False,
        )
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID
    assert "billing/invoices.csv" in str(caught.value)


def test_byte_flip_in_csv_fails_offline_install(tampered: Path) -> None:
    flip_one_byte(tampered / "v1" / "csv" / "billing" / "invoices.csv")
    with pytest.raises(FixtureIntegrityError):
        install_vantara_tables(duckdb.connect(), "v1")


def test_rehashed_manifest_is_rejected_by_the_pin(tampered: Path) -> None:
    csv_file = tampered / "v1" / "csv" / "billing" / "invoices.csv"
    flip_one_byte(csv_file)
    manifest_path = tampered / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["file_hashes"]["csv"]["v1"]["billing/invoices.csv"] = hashlib.sha256(
        csv_file.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with pytest.raises(ValueError):
        verify_pinned_manifest(PINNED_TINY_MANIFEST_SHA256)
    with pytest.raises(FixtureIntegrityError):
        load_csvs_into_dev(
            duckdb.connect(),
            workflow_id=WORKFLOW,
            version="v1",
            selected=(INVOICES,),
            flattened=False,
        )


def test_supervisor_does_not_derive_the_expected_digest_from_the_file() -> None:
    source = Path("src/aide/app/supervisor.py").read_text(encoding="utf-8")
    assert "manifest_sha256=tiny_manifest_digest()" not in source
    assert "manifest_sha256=PINNED_TINY_MANIFEST_SHA256" in source
