"""Land the golden intake feed from CSV, JSON, Parquet or SQL into the warehouse fake.

The product has no generic file-ingestion path: its only ingestion is the pinned
Vantara CSV load (audit section 3, "Ingestion"). These helpers land each feed
format the same way, as a raw text table and then a typed table built with
``TRY_CAST``. The product's own profiling and sampling then run on the typed table.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from tests.e2e.golden.build import FEED_COLUMNS, SOURCES

from aide.connectors.base.context import CallContext
from aide.connectors.snowflake.fake import FakeSnowflakeConnector
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO
from aide.domain.sql import AssetKind, AssetRef

FORMATS = ("csv", "json", "parquet", "sql")
FEED_ADDRESS = ("VANTARA_RAW", "INTAKE", "INVOICE_FEED")
FEED_IDENT = ".".join(FEED_ADDRESS)
FEED_TYPES = {
    "INVOICE_ID": "INTEGER",
    "CUSTOMER_ID": "INTEGER",
    "CURRENCY": "VARCHAR",
    "ISSUE_DATE": "DATE",
    "TOTAL_AMOUNT": "DECIMAL(18, 2)",
    "BILLING_EMAIL": "VARCHAR",
    "NOTES": "VARCHAR",
}


def _raw_select(conn: Any, fmt: str) -> str:
    path = SOURCES / f"invoice_feed.{fmt}"
    varchar = ", ".join(f"'{column}': 'VARCHAR'" for column in FEED_COLUMNS)
    if fmt == "csv":
        return f"SELECT * FROM read_csv('{path}', header = true, all_varchar = true)"
    if fmt == "json":
        return f"SELECT * FROM read_json('{path}', format = 'array', columns = {{{varchar}}})"
    if fmt == "parquet":
        return f"SELECT * FROM read_parquet('{path}')"
    if fmt == "sql":
        conn.execute("CREATE SCHEMA IF NOT EXISTS feed_sql")
        conn.execute("SET schema = 'feed_sql'")
        try:
            conn.execute(Path(path).read_text(encoding="utf-8"))
        finally:
            conn.execute("SET schema = 'main'")
        return "SELECT * FROM feed_sql.invoice_feed"
    raise ValueError(f"unknown feed format {fmt}")


def land_feed(conn: Any, fmt: str) -> dict[str, int]:
    """Create the typed feed table and return per-column type-cast failure counts."""
    columns = ", ".join(f'CAST("{column}" AS VARCHAR) AS "{column}"' for column in FEED_COLUMNS)
    conn.execute(
        f"CREATE OR REPLACE TEMP TABLE raw_feed AS SELECT {columns} FROM ({_raw_select(conn, fmt)})"
    )
    typed = ", ".join(
        f'TRY_CAST("{column}" AS {sql_type}) AS "{column}"'
        for column, sql_type in FEED_TYPES.items()
    )
    conn.execute(f'CREATE OR REPLACE TABLE "{FEED_IDENT}" AS SELECT {typed} FROM raw_feed')
    failures: dict[str, int] = {}
    for column, sql_type in FEED_TYPES.items():
        row = conn.execute(
            f'SELECT count(*) FROM raw_feed WHERE "{column}" IS NOT NULL '
            f'AND TRY_CAST("{column}" AS {sql_type}) IS NULL'
        ).fetchone()
        if row is not None and row[0]:
            failures[column] = int(row[0])
    return failures


def typed_rows(conn: Any) -> list[tuple[Any, ...]]:
    return [
        tuple(row) for row in conn.execute(f'SELECT * FROM "{FEED_IDENT}" ORDER BY ALL').fetchall()
    ]


def warehouse_with_feed(fmt: str) -> tuple[FakeSnowflakeConnector, dict[str, int]]:
    warehouse = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    failures = land_feed(warehouse._conn, fmt)
    return warehouse, failures


def asset(address: tuple[str, str, str] = FEED_ADDRESS) -> AssetRef:
    return AssetRef(
        connector_id=FAKE_SNOWFLAKE_RO.connector_id,
        address=address,
        kind=AssetKind.TABLE,
        platform_type="snowflake",
    )


def call_context() -> CallContext:
    return CallContext(
        workflow_id=uuid4(),
        phase_run_id=uuid4(),
        task_id=uuid4(),
        operation_idempotency_key="a" * 64,
        resolved_input_digest="b" * 64,
        contract_snapshot_id=uuid4(),
        attempt_id=uuid4(),
        attempt_number=1,
        claim_epoch=1,
        cancellation_epoch=0,
        deadline=datetime.now(UTC) + timedelta(minutes=5),
        external_correlation="golden-e2e",
    )
