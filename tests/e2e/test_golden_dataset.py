"""The golden dataset itself, and the product's profiling of its multi-format feed.

No PostgreSQL needed. Pipeline runs live in ``test_golden_pipeline.py``.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from tests.e2e.golden import build
from tests.e2e.golden_feed import (
    FEED_ADDRESS,
    FEED_IDENT,
    FORMATS,
    asset,
    call_context,
    land_feed,
    typed_rows,
    warehouse_with_feed,
)
from tests.e2e.golden_support import EXPECTED, GOLDEN_PACKAGE, customer_sk

import aide.quality.business_oracle as business_oracle
from aide.capabilities.io import Budget, ProfileDatasetInput, SampleDatasetInput
from aide.connectors.snowflake.fake import FakeSnowflakeConnector
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO
from aide.profiling.fixtures import load_pii_columns
from aide.profiling.masking import mask_profile_columns

pytestmark = pytest.mark.e2e_golden

TINY = GOLDEN_PACKAGE / "fixtures" / "tiny"
BUDGET = Budget(max_rows=10_000, max_bytes=10_000_000, max_seconds=30)
FEED = EXPECTED["feed_profile"]


def _data_rows(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as handle:
        return sum(1 for _ in csv.reader(handle)) - 1


# --- the dataset -----------------------------------------------------------------


def test_derived_files_are_up_to_date(tmp_path: Path) -> None:
    for v1_path in sorted((TINY / "v1" / "csv").rglob("*.csv")):
        v2_path = TINY / "v2" / v1_path.relative_to(TINY / "v1")
        assert v2_path.read_text(encoding="utf-8") == build.v2_text(v1_path), v2_path
    assert (TINY / "manifest.json").read_text(encoding="utf-8") == build.manifest_text()
    sources = build.SOURCES
    assert (sources / "invoice_feed.json").read_text(encoding="utf-8") == build.feed_json_text()
    assert (sources / "invoice_feed.sql").read_text(encoding="utf-8") == build.feed_sql_text()
    fresh = tmp_path / "feed.parquet"
    build.write_feed_parquet(fresh)
    conn = duckdb.connect()
    committed = conn.execute(
        f"SELECT * FROM read_parquet('{sources / 'invoice_feed.parquet'}')"
    ).fetchall()
    assert committed == conn.execute(f"SELECT * FROM read_parquet('{fresh}')").fetchall()


def test_source_row_counts_match_the_documented_counts() -> None:
    root = TINY / "v1" / "csv"
    counts = {
        f"{path.parent.name}.{path.stem}": _data_rows(path) for path in sorted(root.rglob("*.csv"))
    }
    assert counts == EXPECTED["source_row_counts"]


def test_v2_differs_from_v1_only_by_the_invoice_status_rename() -> None:
    v1 = (TINY / "v1" / "csv" / "billing" / "invoices.csv").read_text(encoding="utf-8")
    v2 = (TINY / "v2" / "csv" / "billing" / "invoices.csv").read_text(encoding="utf-8")
    assert v1.splitlines()[0].split(",")[5] == "INVOICE_STATUS"
    assert v2.splitlines()[0].split(",")[5] == "STATUS"
    assert v1.splitlines()[1:] == v2.splitlines()[1:]


def test_manifest_pins_every_golden_csv() -> None:
    manifest = json.loads((TINY / "manifest.json").read_text(encoding="utf-8"))
    for version in ("v1", "v2"):
        root = TINY / version / "csv"
        pinned = manifest["file_hashes"]["csv"][version]
        assert pinned == {
            path.relative_to(root).as_posix(): build.sha256_file(path)
            for path in sorted(root.rglob("*.csv"))
        }


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_repo_oracle_agrees_with_the_hand_computed_mart(
    monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    """The repo's independent oracle (no dbt SQL) corroborates the hand computation."""
    monkeypatch.setattr(business_oracle, "PACKAGE_ROOT", GOLDEN_PACKAGE)
    expectation = business_oracle.expect_business_correctness(version)
    rows = sorted(
        (
            row.customer_sk,
            row.date_day,
            row.currency,
            row.invoiced_amount.quantize(Decimal("0.01")),
            row.paid_amount.quantize(Decimal("0.01")),
            row.refunded_amount.quantize(Decimal("0.01")),
            row.net_paid_amount.quantize(Decimal("0.01")),
        )
        for row in expectation.mart_rows
    )
    expected = sorted(
        (customer_sk(cid), day, cur, *(Decimal(value) for value in amounts))
        for cid, day, cur, *amounts in EXPECTED["mart_rows"]
    )
    assert rows == expected
    dedup = EXPECTED["dedup"]
    assert expectation.dropped_duplicate_payments == len(dedup["dropped_payment_ids"])
    assert expectation.refunds_on_dropped_payments == dedup["refunds_on_dropped_payments"]
    assert list(expectation.surviving_account_ids) == dedup["surviving_account_ids"]
    assert list(expectation.deleted_account_ids) == dedup["deleted_account_ids"]
    assert expectation.unknown_invoice_count == dedup["unknown_invoice_count"]
    assert expectation.deleted_accounts_in_survivors == ()


# --- the multi-format feed: ingestion -----------------------------------------------


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_feed_format_lands_the_same_typed_rows(fmt: str) -> None:
    reference = duckdb.connect()
    land_feed(reference, "csv")
    conn = duckdb.connect()
    failures = land_feed(conn, fmt)
    assert typed_rows(conn) == typed_rows(reference)
    assert len(typed_rows(conn)) == FEED["row_count"]
    # Planted type drift: "abc" in TOTAL_AMOUNT and "not-a-date" in ISSUE_DATE.
    assert failures == FEED["cast_failures"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_feed_exact_duplicate_row_is_visible(fmt: str) -> None:
    conn = duckdb.connect()
    land_feed(conn, fmt)
    row = conn.execute(
        f'SELECT count(*) - count(DISTINCT ("INVOICE_ID", "CUSTOMER_ID", "CURRENCY", '
        f'"ISSUE_DATE", "TOTAL_AMOUNT", "BILLING_EMAIL", "NOTES")) FROM "{FEED_IDENT}"'
    ).fetchone()
    assert row is not None and row[0] == FEED["exact_duplicate_rows"]


# --- the multi-format feed: the product's profiling and sampling -------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", FORMATS)
async def test_product_profile_of_the_feed_matches_hand_computed(fmt: str) -> None:
    warehouse, _ = warehouse_with_feed(fmt)
    profile = await warehouse.profile_dataset(
        ProfileDatasetInput(asset=asset(), budget=BUDGET), call_context()
    )
    assert profile.row_count == FEED["row_count"]
    by_name = {column.name: column for column in profile.columns}
    assert set(by_name) == set(FEED["columns"])
    for name, stats in FEED["columns"].items():
        column = by_name[name]
        assert Decimal(str(column.null_ratio)) == Decimal(stats["null_ratio"]), name
        assert Decimal(str(column.distinct_ratio)) == Decimal(stats["distinct_ratio"]), name
        if "min" in stats:
            assert str(column.min) == str(stats["min"]) or Decimal(str(column.min)) == Decimal(
                str(stats["min"])
            ), name
            assert str(column.max) == str(stats["max"]) or Decimal(str(column.max)) == Decimal(
                str(stats["max"])
            ), name
    # The duplicated INVOICE_ID (7 distinct in 8 rows) is not offered as a key.
    assert [key.columns for key in profile.candidate_keys] == FEED["candidate_keys"]


@pytest.mark.asyncio
async def test_product_masks_named_pii_columns_in_the_feed() -> None:
    """The profiling engine's masking (the path the pipeline persists) hides named PII."""
    warehouse, _ = warehouse_with_feed("csv")
    profile = await warehouse.profile_dataset(
        ProfileDatasetInput(asset=asset(), budget=BUDGET), call_context()
    )
    masked = mask_profile_columns(profile.columns, pii_columns=load_pii_columns())
    emails = next(column for column in masked if column.name == "BILLING_EMAIL")
    shown = [item.value_masked for item in emails.top_values]
    assert shown and all("***" in str(value) for value in shown)
    assert emails.min is None and emails.max is None
    dumped = json.dumps([column.model_dump(mode="json") for column in masked])
    for raw in ("ada.example@acme.example", "bo.sample@borealis.example", "ops@cobalt.example"):
        assert raw not in dumped, raw
    sample = await warehouse.sample_dataset(
        SampleDatasetInput(asset=asset(), n=FEED["row_count"]), call_context()
    )
    assert "BILLING_EMAIL" in sample.masked_columns
    assert all(row["BILLING_EMAIL"] is None or "***" in row["BILLING_EMAIL"] for row in sample.rows)


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="E2E-1 (new, no fix PR): connector profile_dataset returns raw min/max "
    "for a name-sensitive column; only the profiling engine strips them",
)
async def test_connector_profile_hides_named_pii_in_min_and_max() -> None:
    warehouse, _ = warehouse_with_feed("csv")
    profile = await warehouse.profile_dataset(
        ProfileDatasetInput(asset=asset(), budget=BUDGET), call_context()
    )
    emails = next(column for column in profile.columns if column.name == "BILLING_EMAIL")
    assert emails.min is None or "***" in str(emails.min), emails.min
    assert emails.max is None or "***" in str(emails.max), emails.max


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="F-L7: PII inside free-text columns is not masked")
async def test_product_masks_pii_inside_free_text_profile_values() -> None:
    warehouse, _ = warehouse_with_feed("csv")
    profile = await warehouse.profile_dataset(
        ProfileDatasetInput(asset=asset(), budget=BUDGET), call_context()
    )
    dumped = json.dumps(profile.model_dump(mode="json"))
    for raw in FEED["raw_pii_in_free_text"]:
        assert raw not in dumped, raw


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="F-L7: PII inside free-text columns is not masked")
async def test_product_masks_pii_inside_free_text_sample_rows() -> None:
    warehouse, _ = warehouse_with_feed("csv")
    sample = await warehouse.sample_dataset(
        SampleDatasetInput(asset=asset(), n=FEED["row_count"]), call_context()
    )
    dumped = json.dumps(list(sample.rows), default=str)
    for raw in FEED["raw_pii_in_free_text"]:
        assert raw not in dumped, raw


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="F-L6: a 99.5%-unique column is reported as a key")
async def test_near_unique_column_is_not_a_candidate_key() -> None:
    """200 ids where id 1 appears twice: 199 distinct / 200 rows = 0.995 uniqueness."""
    warehouse = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    address = ("VANTARA_RAW", "INTAKE", "NEAR_KEY")
    warehouse._conn.execute(
        f'CREATE TABLE "{".".join(address)}" AS '
        "SELECT CASE WHEN i = 200 THEN 1 ELSE i END AS ORDER_ID FROM range(1, 201) t(i)"
    )
    profile = await warehouse.profile_dataset(
        ProfileDatasetInput(asset=asset(address), budget=BUDGET), call_context()
    )
    assert profile.row_count == 200
    assert profile.candidate_keys == ()
    assert profile.duplicate_groups_estimate == 1


def test_feed_address_is_inside_the_read_only_allow_list() -> None:
    assert FAKE_SNOWFLAKE_RO.allow_list.contains_asset(asset(FEED_ADDRESS))
