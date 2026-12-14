"""F-M3/F-M4/F-L8 regression: invalid or empty fixture sources fail cleanly and classified."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import duckdb
import pytest
from synthetic.vantara.validation import SourceDataInvalidError, validate_source_csv
from tests.fixture_pinning import repin_fixture_tree

import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.connectors.snowflake.manifest import (
    flattened_ident,
    load_csvs_into_dev,
    workflow_source_address,
)
from aide.domain.failures import FailureClass
from aide.profiling.fixtures import DEMO_SELECTED_ADDRESSES, install_vantara_tables

TINY = Path("synthetic/vantara/fixtures/tiny")
WORKFLOW = UUID("12345678-1234-5678-1234-567812345678")
PAYMENTS = ("VANTARA_RAW", "PAYMENTS", "PAYMENTS")
REFUNDS = ("VANTARA_RAW", "PAYMENTS", "REFUNDS")


def copy_tiny(tmp_path: Path) -> tuple[Path, Path]:
    package = tmp_path / "pkg"
    tiny = package / "fixtures" / "tiny"
    shutil.copytree(TINY, tiny)
    return package, tiny


def zero_byte(tiny: Path, relative: str) -> None:
    for version in ("v1", "v2"):
        (tiny / version / "csv" / relative).write_bytes(b"")


def header_only(tiny: Path, relative: str) -> None:
    for version in ("v1", "v2"):
        path = tiny / version / "csv" / relative
        path.write_text(path.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")


def bad_total_amount(tiny: Path) -> None:
    for version in ("v1", "v2"):
        path = tiny / version / "csv" / "billing" / "invoices.csv"
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        header = lines[0].rstrip("\n").split(",")
        index = header.index("TOTAL_AMOUNT")
        cells = lines[1].rstrip("\n").split(",")
        cells[index] = "abc"
        lines[1] = ",".join(cells) + "\n"
        path.write_text("".join(lines), encoding="utf-8")


@pytest.fixture
def redirected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    package, tiny = copy_tiny(tmp_path)
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    return tiny


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_committed_fixtures_still_install_and_load(version: str) -> None:
    conn = duckdb.connect()
    install_vantara_tables(conn, version)
    loaded = load_csvs_into_dev(
        conn,
        workflow_id=WORKFLOW,
        version=version,
        selected=DEMO_SELECTED_ADDRESSES,
        flattened=False,
    )
    assert all(item.row_count > 0 for item in loaded)


def test_zero_byte_csv_is_classified_on_install(
    redirected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zero_byte(redirected, "payments/refunds.csv")
    repin_fixture_tree(redirected, monkeypatch)
    with pytest.raises(SourceDataInvalidError) as caught:
        install_vantara_tables(duckdb.connect(), "v1")
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID
    assert "refunds.csv" in str(caught.value)


def test_zero_byte_csv_is_classified_on_dev_load(
    redirected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zero_byte(redirected, "payments/refunds.csv")
    repin_fixture_tree(redirected, monkeypatch)
    with pytest.raises(SourceDataInvalidError) as caught:
        load_csvs_into_dev(
            duckdb.connect(),
            workflow_id=WORKFLOW,
            version="v1",
            selected=(REFUNDS,),
            flattened=False,
        )
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID


def test_bad_typed_value_is_classified_without_echoing_it(
    redirected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad_total_amount(redirected)
    repin_fixture_tree(redirected, monkeypatch)
    with pytest.raises(SourceDataInvalidError) as caught:
        install_vantara_tables(duckdb.connect(), "v1")
    message = str(caught.value)
    assert "TOTAL_AMOUNT" in message
    assert "abc" not in message


def test_header_mismatch_is_classified(redirected: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for version in ("v1", "v2"):
        path = redirected / version / "csv" / "payments" / "payments.csv"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("PAID_AT", "PAID_ON", 1), encoding="utf-8")
    repin_fixture_tree(redirected, monkeypatch)
    with pytest.raises(SourceDataInvalidError) as caught:
        install_vantara_tables(duckdb.connect(), "v1")
    assert "header" in str(caught.value)


@pytest.mark.parametrize("flattened", [False, True])
def test_header_only_source_loads_as_typed_empty_table(
    redirected: Path, monkeypatch: pytest.MonkeyPatch, flattened: bool
) -> None:
    header_only(redirected, "payments/payments.csv")
    repin_fixture_tree(redirected, monkeypatch)
    conn = duckdb.connect()
    loaded = load_csvs_into_dev(
        conn,
        workflow_id=WORKFLOW,
        version="v1",
        selected=(PAYMENTS,),
        flattened=flattened,
    )
    assert loaded[0].row_count == 0
    target = workflow_source_address(WORKFLOW, PAYMENTS)
    ident = f'"{flattened_ident(target)}"' if flattened else f'"{target[1]}"."{target[2]}"'
    conn.execute(f"SELECT timezone('UTC', PAID_AT), AMOUNT + 0 FROM {ident}").fetchall()


def set_cell(tiny: Path, relative: str, column: str, value: str) -> str:
    """Set ``column`` on the first data row of ``relative`` (both versions); return that row."""
    row_text = ""
    for version in ("v1", "v2"):
        path = tiny / version / "csv" / relative
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        index = lines[0].rstrip("\n").split(",").index(column)
        cells = lines[1].rstrip("\n").split(",")
        cells[index] = value
        row_text = ",".join(cells)
        lines[1] = row_text + "\n"
        path.write_text("".join(lines), encoding="utf-8")
    return row_text


@pytest.mark.parametrize(
    ("relative", "column", "value"),
    [
        ("billing/invoice_lines.csv", "SERVICE_PERIOD_START", "20250326"),
        ("billing/invoice_lines.csv", "_EXTRACT_DATE", "20260701"),
        ("payments/payments.csv", "PAID_AT", "20260109T162117"),
    ],
    ids=["compact_date", "compact_extract_date", "compact_timestamp"],
)
@pytest.mark.parametrize("loader", ["install", "dev_load"])
def test_compact_dates_fail_validation_without_echoing_the_line(
    redirected: Path,
    relative: str,
    column: str,
    value: str,
    loader: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Griller round 1 on #53: Python accepts 20250326 as an ISO date, DuckDB then fails
    # the COPY with a raw error that echoes the CSV line.
    row_text = set_cell(redirected, relative, column, value)
    repin_fixture_tree(redirected, monkeypatch)
    table = "INVOICE_LINES" if relative.startswith("billing") else "PAYMENTS"
    schema = "BILLING" if relative.startswith("billing") else "PAYMENTS"
    with pytest.raises(SourceDataInvalidError) as caught:
        if loader == "install":
            install_vantara_tables(duckdb.connect(), "v1")
        else:
            load_csvs_into_dev(
                duckdb.connect(),
                workflow_id=WORKFLOW,
                version="v1",
                selected=(("VANTARA_RAW", schema, table),),
                flattened=False,
            )
    message = str(caught.value)
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID
    assert column in message
    assert value not in message
    assert row_text not in message


# Griller round-2 follow-up: Python's float() and int() accept nan, inf, 1e400 (overflows to
# inf) and 1_000, none of which is a real number in a source CSV.
@dataclass(frozen=True)
class _Declared:
    name: str
    duckdb_type: str


def _one_column_csv(tmp_path: Path, value: str) -> Path:
    path = tmp_path / "amounts.csv"
    path.write_text(f"AMOUNT\n{value}\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("duckdb_type", "value"),
    [
        ("DOUBLE", "nan"),
        ("DOUBLE", "NaN"),
        ("DOUBLE", "inf"),
        ("DOUBLE", "-Infinity"),
        ("DOUBLE", "1e400"),
        ("DOUBLE", "1_000"),
        ("DOUBLE", "1_000.50"),
        ("INTEGER", "1_000"),
        ("BIGINT", "1_000"),
        ("INTEGER", "nan"),
    ],
)
def test_non_finite_and_underscored_numbers_fail_validation(
    tmp_path: Path, duckdb_type: str, value: str
) -> None:
    path = _one_column_csv(tmp_path, value)
    with pytest.raises(SourceDataInvalidError) as caught:
        validate_source_csv(path, [_Declared("AMOUNT", duckdb_type)])
    message = str(caught.value)
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID
    assert "column AMOUNT row 2" in message
    assert value not in message


@pytest.mark.parametrize(
    ("duckdb_type", "value"),
    [
        ("DOUBLE", "12.50"),
        ("DOUBLE", "-3"),
        ("DOUBLE", "0.0"),
        ("DOUBLE", "1e3"),
        ("DOUBLE", "-2.5E-4"),
        ("INTEGER", "42"),
        ("INTEGER", "-7"),
        ("BIGINT", "9007199254740993"),
    ],
)
def test_plain_numbers_still_pass_validation(tmp_path: Path, duckdb_type: str, value: str) -> None:
    path = _one_column_csv(tmp_path, value)
    assert validate_source_csv(path, [_Declared("AMOUNT", duckdb_type)]) == 1
