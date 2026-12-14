"""Pinned Vantara tiny-fixture dual-load helpers for the interview DEV namespace.

Loads local CSV files into workflow-scoped AIDE_DEV objects. Never SELECTs
from VANTARA_RAW. `snowflake_ro` remains the only product identity that reads RAW.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from uuid import UUID

from synthetic.vantara.config import PACKAGE_ROOT
from synthetic.vantara.integrity import (
    PINNED_TINY_MANIFEST_SHA256,
    FixtureIntegrityError,
    verify_pinned_csv,
)
from synthetic.vantara.schema import TABLES, ColumnDef, invoice_columns_for_version
from synthetic.vantara.validation import validate_source_csv

from aide.capabilities.io import LoadedSourceTable
from aide.connectors.snowflake.namespace import (
    DEV_DATABASE,
    require_dev_namespace,
    workflow_short_id,
)
from aide.domain.failures import FailureClass
from aide.domain.sql import AssetKind, AssetRef

TINY_MANIFEST_PATH = PACKAGE_ROOT / "fixtures" / "tiny" / "manifest.json"
_UNSAFE_RAW = "VANTARA_RAW"


def tiny_manifest_digest() -> str:
    return hashlib.sha256(TINY_MANIFEST_PATH.read_bytes()).hexdigest()


def verify_pinned_manifest(expected_sha256: str) -> str:
    digest = tiny_manifest_digest()
    if digest != expected_sha256.lower():
        raise ValueError("pinned Vantara tiny manifest digest does not match")
    return digest


def verify_fixture_csv(path: Path, version: str) -> None:
    """Check one tiny-fixture CSV against the pinned manifest's per-file SHA-256."""
    verify_pinned_csv(path, version, manifest_path=TINY_MANIFEST_PATH)


def csv_path_for(address: tuple[str, str, str], version: str) -> Path:
    return (
        PACKAGE_ROOT
        / "fixtures"
        / "tiny"
        / version
        / "csv"
        / address[1].lower()
        / (f"{address[2].lower()}.csv")
    )


def workflow_source_address(
    workflow_id: UUID, source: tuple[str, str, str]
) -> tuple[str, str, str]:
    _database, schema, table = source
    return (DEV_DATABASE, f"{workflow_short_id(workflow_id)}_{schema}", table)


def flattened_ident(address: tuple[str, ...]) -> str:
    return ".".join(part.upper() for part in address)


def declared_columns(address: tuple[str, str, str], version: str) -> tuple[ColumnDef, ...]:
    key = f"{address[1].lower()}.{address[2].lower()}"
    if key == "billing.invoices":
        return invoice_columns_for_version(version)
    return TABLES[key].columns


def _empty_table_sql(columns: tuple[ColumnDef, ...]) -> str:
    # Mirror what read_csv_auto infers for the committed ISO-8601 "+00:00" values so
    # an empty source binds exactly like a populated one in the generated models.
    def sql_type(column: ColumnDef) -> str:
        if column.duckdb_type == "TIMESTAMP":
            return "TIMESTAMPTZ"
        if column.duckdb_type == "UUID" or column.duckdb_type.startswith("VARCHAR"):
            return "VARCHAR"
        return column.duckdb_type

    return ", ".join(f'"{column.name}" {sql_type(column)}' for column in columns)


def schema_sha256(columns: tuple[str, ...]) -> str:
    payload = ",".join(columns).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_csvs_into_dev(
    conn: Any,
    *,
    workflow_id: UUID,
    version: str,
    selected: tuple[tuple[str, str, str], ...],
    flattened: bool,
) -> tuple[LoadedSourceTable, ...]:
    """Copy pinned CSVs into workflow DEV schemas. Never queries VANTARA_RAW."""
    if version not in {"v1", "v2"}:
        raise ValueError("fixture version must be v1 or v2")
    loaded: list[LoadedSourceTable] = []
    for source in selected:
        target = workflow_source_address(workflow_id, source)
        require_dev_namespace(
            AssetRef(
                connector_id="snowflake_dev",
                address=target,
                kind=AssetKind.TABLE,
                platform_type="snowflake",
            ),
            workflow_id,
        )
        csv_file = csv_path_for(source, version)
        if not csv_file.is_file():
            raise FileNotFoundError(f"pinned fixture CSV missing: {csv_file}")
        verify_fixture_csv(csv_file, version)
        declared = declared_columns(source, version)
        data_rows = validate_source_csv(csv_file, declared)
        columns = tuple(column.name for column in declared)
        if flattened:
            ident = f'"{flattened_ident(target)}"'
        else:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{target[1]}"')
            ident = f'"{target[1]}"."{target[2]}"'
        conn.execute(f"DROP TABLE IF EXISTS {ident}")
        if data_rows == 0:
            conn.execute(f"CREATE TABLE {ident} ({_empty_table_sql(declared)})")
        else:
            conn.execute(
                f"CREATE TABLE {ident} AS SELECT * FROM read_csv_auto(?, HEADER=TRUE)",
                [str(csv_file.resolve())],
            )
        count_row = conn.execute(f"SELECT COUNT(*) FROM {ident}").fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0
        loaded.append(
            LoadedSourceTable(
                address=target,
                schema_name=target[1],
                row_count=row_count,
                schema_sha256=schema_sha256(columns),
            )
        )
    return tuple(loaded)


__all__ = [
    "PINNED_TINY_MANIFEST_SHA256",
    "FixtureIntegrityError",
    "load_csvs_into_dev",
    "tiny_manifest_digest",
    "verify_fixture_csv",
    "verify_pinned_manifest",
]


def reject_raw_sql(sql: str) -> None:
    if _UNSAFE_RAW in sql.upper():
        from aide.connectors.snowflake.errors import SnowflakeMappedError

        raise SnowflakeMappedError(
            FailureClass.UNSAFE_OPERATION,
            "DEV load must not read or write VANTARA_RAW",
        )
