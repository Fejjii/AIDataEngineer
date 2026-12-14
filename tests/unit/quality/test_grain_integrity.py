"""F-H1 regression: duplicated invoice headers must not pass the grain and reconciliation gates."""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import duckdb
import pytest
import yaml
from tests.unit.quality.test_business_correctness import _build

from aide.capabilities.io import GenerateTransformationInput
from aide.connectors.dbt.fake import FakeDbtConnector
from aide.generation.vantara import generate_vantara_transformation
from aide.modelling.constants import REQUIRED_DEMO_MODELS
from aide.modelling.demo_design import vantara_model_design
from aide.quality.interview import evaluate_interview_quality

WORKFLOW = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
TINY = Path("synthetic/vantara/fixtures/tiny")
GRAIN_KEYS = {
    "stg_billing__invoices": "invoice_id",
    "stg_billing__invoice_lines": "invoice_line_id",
    "stg_payments__payments": "payment_id",
    "fct_invoice_line": "invoice_line_id",
    "fct_payment": "payment_id",
    "dim_customer": "customer_sk",
    "dim_date": "date_day",
}


def duplicate_invoice_headers(tiny_root: Path, destination: Path, *, count: int) -> Path:
    """Copy the tiny fixture tree and append ``count`` duplicated invoice header rows."""
    shutil.copytree(tiny_root, destination)
    for version in ("v1", "v2"):
        invoices = destination / version / "csv" / "billing" / "invoices.csv"
        rows = invoices.read_text(encoding="utf-8").splitlines(keepends=True)
        if not rows[-1].endswith("\n"):
            rows[-1] += "\n"
        invoices.write_text("".join(rows + rows[1 : 1 + count]), encoding="utf-8")
    return destination


def _schema_tests(version: str) -> list[tuple[str, str, str]]:
    generated = generate_vantara_transformation(
        GenerateTransformationInput(
            workflow_id=WORKFLOW,
            model_design=vantara_model_design(),
            fixture_version=version,  # type: ignore[arg-type]
        )
    )
    schema = next(item for item in generated.files if item.path == "models/schema.yml")
    payload = yaml.safe_load(schema.content)
    found: list[tuple[str, str, str]] = []
    for model in payload["models"]:
        for column in model.get("columns") or []:
            for test in column.get("tests") or []:
                kind = test if isinstance(test, str) else next(iter(test))
                found.append((str(model["name"]), str(column["name"]), str(kind)))
    return found


def _failing_schema_tests(conn: duckdb.DuckDBPyConnection, version: str) -> set[str]:
    # Same generic-test implementation the offline demo uses (FakeDbtConnector).
    fake = cast(Any, SimpleNamespace(_conn=conn))
    failing: set[str] = set()
    for model, column, kind in _schema_tests(version):
        if model not in REQUIRED_DEMO_MODELS:
            continue
        status, _ = FakeDbtConnector._generic_test(fake, model, column, kind)
        if status != "pass":
            failing.add(f"{kind}:{model}.{column}")
    return failing


def _quality(conn: duckdb.DuckDBPyConnection) -> dict[str, bool]:
    report = evaluate_interview_quality(
        lambda sql: conn.execute(sql), required_models=REQUIRED_DEMO_MODELS
    )
    return {item.check_id: item.passed for item in report.checks} | {"__all__": report.passed}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_generated_schema_tests_cover_grain_keys_with_unique(version: str) -> None:
    tests = set(_schema_tests(version))
    missing = {
        f"{model}.{column}"
        for model, column in GRAIN_KEYS.items()
        if (model, column, "unique") not in tests
    }
    assert not missing, f"grain keys without a unique test: {sorted(missing)}"


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_control_fixture_passes_grain_gates(version: str) -> None:
    conn = _build(version, "UTC")
    assert _failing_schema_tests(conn, version) == set()
    quality = _quality(conn)
    assert quality["__all__"], quality
    assert quality["fct_invoice_line_grain_unique"]
    assert quality["invoice_line_total_matches_source_lines"]


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_duplicate_invoice_headers_fail_grain_gates(version: str, tmp_path: Path) -> None:
    root = duplicate_invoice_headers(TINY, tmp_path / "tiny", count=5)
    conn = _build(version, "UTC", fixture_root=root)
    lines, distinct = conn.execute(
        'SELECT count(*), count(DISTINCT invoice_line_id) FROM "AIDE_DEV"."fct_invoice_line"'
    ).fetchone() or (0, 0)
    assert lines > distinct, "fixture mutation did not create a fan-out"

    failing = _failing_schema_tests(conn, version)
    assert "unique:stg_billing__invoices.invoice_id" in failing
    assert "unique:fct_invoice_line.invoice_line_id" in failing

    quality = _quality(conn)
    assert quality["__all__"] is False
    assert quality["fct_invoice_line_grain_unique"] is False
    assert quality["invoice_line_total_matches_source_lines"] is False


def drop_invoice_headers(tiny_root: Path, destination: Path, *, count: int) -> Path:
    """Copy the tiny fixture tree and delete ``count`` invoice headers that have lines."""
    shutil.copytree(tiny_root, destination)
    for version in ("v1", "v2"):
        csv_root = destination / version / "csv" / "billing"
        lines = (csv_root / "invoice_lines.csv").read_text(encoding="utf-8").splitlines()
        line_header = lines[0].split(",")
        with_lines = {row.split(",")[line_header.index("INVOICE_ID")] for row in lines[1:]}
        invoices = csv_root / "invoices.csv"
        rows = invoices.read_text(encoding="utf-8").splitlines(keepends=True)
        id_index = rows[0].rstrip("\n").split(",").index("INVOICE_ID")
        dropped: set[str] = set()
        kept = [rows[0]]
        for row in rows[1:]:
            invoice_id = row.rstrip("\n").split(",")[id_index]
            if len(dropped) < count and invoice_id in with_lines:
                dropped.add(invoice_id)
                continue
            kept.append(row)
        assert len(dropped) == count, "fixture has too few invoices with lines"
        invoices.write_text("".join(kept), encoding="utf-8")
    return destination


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_lines_without_an_invoice_header_fail_the_revenue_check(
    version: str, tmp_path: Path
) -> None:
    # Griller round 1 on #50: orphan lines must not drop out of both sides silently.
    root = drop_invoice_headers(TINY, tmp_path / "tiny", count=3)
    conn = _build(version, "UTC", fixture_root=root)
    quality = _quality(conn)
    assert quality["invoice_line_total_matches_source_lines"] is False
    assert quality["__all__"] is False
