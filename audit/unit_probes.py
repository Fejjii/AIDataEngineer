# ruff: noqa  -- audit harness (Phase 1), not product code
"""Direct probes of pure functions with synthetic edge inputs (no network, no credentials)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

import duckdb

from aide.domain.sql import SqlText
from aide.policy.sql.classifier import classify_sql
from aide.profiling.masking import column_is_sensitive, mask_row, mask_value

OUT = Path(__file__).resolve().parent / "out" / "generic"


def section(t: str) -> None:
    print(f"\n### {t}")


section("SQL classifier (policy) on adversarial SQL")
CASES = {
    "plain select": "SELECT 1",
    "multi-stmt drop": "SELECT 1; DROP TABLE VANTARA_RAW.BILLING.INVOICES",
    "comment-hidden drop": "SELECT 1 /* ; */ ; -- \nDROP TABLE X",
    "CTAS": "CREATE TABLE AIDE_DEV.T AS SELECT * FROM VANTARA_RAW.BILLING.INVOICES",
    "delete": "DELETE FROM VANTARA_RAW.BILLING.INVOICES",
    "merge": "MERGE INTO T USING S ON T.ID=S.ID WHEN MATCHED THEN DELETE",
    "copy into stage": "COPY INTO @my_stage FROM VANTARA_RAW.BILLING.INVOICES",
    "execute immediate": "EXECUTE IMMEDIATE 'DROP TABLE X'",
    "call proc": "CALL SYSTEM$WAIT(10)",
    "select with system fn": "SELECT SYSTEM$GET_PRIVILEGES()",
    "grant": "GRANT ALL ON DATABASE VANTARA_RAW TO ROLE PUBLIC",
    "unicode ident": 'SELECT "Zoë_名" FROM "VANTARA_RAW"."BILLING"."CUSTOMERS"',
    "empty": "",
    "garbage": "SELEKT * FRM",
    "select into (sqlite/pg style)": "SELECT * INTO NEWT FROM INVOICES",
    "use role": "USE ROLE ACCOUNTADMIN",
    "alter session": "ALTER SESSION SET QUERY_TAG='x'",
    "put file": "PUT file:///etc/passwd @~",
    "select from external url fn": "SELECT * FROM TABLE(INFER_SCHEMA(LOCATION=>'@stage'))",
}
for label, sql in CASES.items():
    try:
        c = classify_sql(SqlText(dialect="snowflake", text=sql), connector_id="snowflake_ro")
        print(
            f"{label:32s} read_only={c.is_read_only!s:5} destructive={c.is_destructive!s:5} "
            f"multi={c.is_multi_statement!s:5} parse_ok={c.parse_ok!s:5} types={list(c.statement_types)} "
            f"unsafe={list(c.unsafe_constructs)[:3]}"
        )
    except Exception as exc:
        print(f"{label:32s} EXC {type(exc).__name__}: {str(exc)[:140]}")

section("PII masking")
row = {
    "CUSTOMER_NAME": "Zoë Ünïcødé",
    "NOTES": "contact jane.doe@example.com",
    "EMAIL": "a.b@example.org",
    "BILLING_ADDRESS": "1 Fake Street, Faketown",
    "IBAN": "DE89370400440532013000",
    "PHONE_NUMBER": "+44 20 7946 0000",
    "TAX_ID": "GB123456789",
}
sens = {k for k in row if column_is_sensitive(k)}
print("sensitive by name:", sorted(sens))
print("masked row:", json.dumps(mask_row(dict(row), sensitive=sens), ensure_ascii=False))
print("mask_value unicode name:", mask_value("東京データ株式会社"))

section("Fake Snowflake profile/sample on edge datasets (CSV, JSON, Parquet, SQLite, large)")
from aide.connectors.base.context import CallContext  # noqa: E402
from aide.capabilities.io import Budget, ProfileDatasetInput, SampleDatasetInput  # noqa: E402
from aide.connectors.snowflake.fake import FakeSnowflakeConnector  # noqa: E402
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO  # noqa: E402
import inspect  # noqa: E402

print(
    "CallContext fields:",
    list(getattr(CallContext, "model_fields", {}) or inspect.signature(CallContext).parameters),
)

from datetime import UTC, datetime, timedelta  # noqa: E402
from aide.connectors.snowflake.fake import _table_ident  # noqa: E402
from aide.domain.sql import AssetKind, AssetRef  # noqa: E402
import aide.connectors.snowflake.fake as fk  # noqa: E402


def ctx() -> CallContext:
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
        external_correlation="audit",
    )


orders = [c for c in fk.CATALOGUE if c[2] == "ORDERS"][0]
addr = orders[0:3]
print("ORDERS catalogue columns:", [c[0] for c in orders[3]])
SOURCES = {
    "csv edge": f"SELECT * FROM read_csv_auto('{OUT / 'orders_edge.csv'}', ALL_VARCHAR=TRUE)",
    "json edge": f"SELECT * FROM read_json_auto('{OUT / 'orders_edge.json'}')",
    "parquet edge": f"SELECT * FROM read_parquet('{OUT / 'orders_edge.parquet'}')",
    "csv header-only": f"SELECT * FROM read_csv_auto('{OUT / 'header_only.csv'}', ALL_VARCHAR=TRUE)",
    "parquet large 300k": f"SELECT * FROM read_parquet('{OUT / 'orders_large.parquet'}')",
}
s = sqlite3.connect(OUT / "orders_edge.sqlite")
sqlite_rows = s.execute("SELECT * FROM ORDERS").fetchall()


async def profile(label: str, select_sql: str | None, rows: list | None = None) -> None:
    c = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    ident = _table_ident(*addr)
    try:
        c._conn.execute(f'DELETE FROM "{ident}"')
        if rows is not None:
            for r in rows:
                c._conn.execute(
                    f'INSERT INTO "{ident}" VALUES (TRY_CAST(? AS DOUBLE),TRY_CAST(? AS DOUBLE),?,TRY_CAST(? AS DOUBLE))',
                    [None if v is None else str(v) for v in r],
                )
        else:
            c._conn.execute(
                f'INSERT INTO "{ident}" SELECT TRY_CAST(ORDER_ID AS DOUBLE), TRY_CAST(CUSTOMER_ID AS DOUBLE), CAST(ORDER_TS AS VARCHAR), TRY_CAST(AMOUNT AS DOUBLE) FROM ({select_sql})'
            )
        asset = AssetRef(
            connector_id=FAKE_SNOWFLAKE_RO.connector_id,
            address=addr,
            kind=AssetKind.TABLE,
            platform_type="snowflake",
        )
        t0 = datetime.now()
        p = await c.profile_dataset(
            ProfileDatasetInput(
                asset=asset, budget=Budget(max_rows=1000, max_bytes=100_000, max_seconds=1)
            ),
            ctx(),
        )
        cols = {
            col.name: (round(col.null_ratio, 3), round(col.distinct_ratio, 3), col.min, col.max)
            for col in p.columns
        }
        smp = (
            await c.sample_dataset(SampleDatasetInput(asset=asset, n=3), ctx())
            if "SampleDatasetInput" in globals()
            else None
        )
        print(
            f"{label:20s} OK rows={p.row_count} cand_keys={[k.columns for k in p.candidate_keys]} "
            f"dup_groups_est={p.duplicate_groups_estimate} sample={[dict(r) for r in smp.rows][:2]} ms={(datetime.now() - t0).total_seconds() * 1000:.0f} cols={cols}"
        )
    except Exception as exc:
        print(f"{label:20s} EXC {type(exc).__name__}: {str(exc).splitlines()[0][:200]}")


async def main() -> None:
    for k, v in SOURCES.items():
        await profile(k, v)
    await profile("sqlite edge", None, rows=sqlite_rows)


asyncio.run(main())
